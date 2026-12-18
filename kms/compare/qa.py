"""Cold-latency QA and the qualitative rubric for the v1/v2 report. Owner: Engineer_5.

`build(out_dir)` writes three files next to each other:

- `qa_<system>.json` — one system, wrapped in `systems` so a later company
  column has the same shape. Latency is the answer function's wall clock on
  a cache directory that this module creates empty. The LLM judge does not
  count toward that clock (`run_eval` already keeps it outside).
- `qualitative.json` — both systems, rubric scores 1–5 (5 is better on every
  axis, including `unsupported`), A/B order shuffled per question.

Scoring reuses `kms.eval.run_eval`. The frozen 36-id gate reuses
`kms.eval.compare.check_regression`. Shared core modules are not modified.
Answer SQLite handles are opened `mode=ro`; `kms/v1` is not imported except
through `kms.versions.load`, and nothing is written to `out/v1_full` or
`out/v2_full`.

The judge model is fixed to Sonnet (`claude-sonnet-5-5`) and uses the shared
LLM cache. Answer calls use a fresh directory under `out_dir/cache/<system>`.
`limit` selects a prefix of the golden file for a smoke run. The 58-question
run is `build(out_dir)` with no limit, after `out/v2_full` exists.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote

from pydantic import BaseModel, Field

from kms.config import REPO_ROOT, get_settings
from kms.eval.compare import check_regression
from kms.eval.run import SLA_MS, TYPES, _percentile, load_golden
from kms.models import Answer

JUDGE_MODEL = "claude-sonnet-5-5"
RUBRIC = [
    {"key": "accuracy", "label": "정확성", "min": 1, "max": 5, "high": "정답과 모순이 없다"},
    {"key": "completeness", "label": "완결성", "min": 1, "max": 5, "high": "조건과 단서를 보존한다"},
    {"key": "citation", "label": "인용 충실도", "min": 1, "max": 5, "high": "인용 문구가 주장을 뒷받침한다"},
    {"key": "conciseness", "label": "간결성", "min": 1, "max": 5, "high": "필요한 말만 한다"},
    {"key": "unsupported", "label": "근거 없는 내용 없음", "min": 1, "max": 5, "high": "근거 없는 문장이 없다"},
]
RUBRIC_KEYS = tuple(row["key"] for row in RUBRIC)
DEFAULT_DBS = {
    "v1": REPO_ROOT / "out" / "v1_full" / "kms.db",
    "v2": REPO_ROOT / "out" / "v2_full" / "kms.db",
}
_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


class _LabeledScore(BaseModel):
    label: str
    accuracy: int
    completeness: int
    citation: int
    conciseness: int
    unsupported: int


class _RubricOut(BaseModel):
    scores: list[_LabeledScore]
    winner: str = Field(description="A label from the prompt, or tie")
    reason: str


def build(
    out_dir: Path,
    *,
    limit: int | None = None,
    answers: dict[str, Callable[..., Any]] | None = None,
    dbs: dict[str, Path] | None = None,
    use_llm: bool | None = None,
    rubric_fn: Callable[..., dict] | None = None,
    seed: int = 0,
) -> Path:
    """Score each system and write qa_<system>.json plus qualitative.json.

    Returns the qualitative.json path. `answers` injects callables for tests.
    When it is omitted, each system is `kms.versions.load(name).answer` on a
    read-only DB. The default DBs are `out/v1_full` and `out/v2_full`.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    names = list(answers) if answers is not None else list(dbs) if dbs is not None else ["v1", "v2"]
    if not names:
        raise ValueError("at least one system is required")
    if len(names) > len(_LABELS):
        raise ValueError("at most 26 systems can be labeled for the rubric")

    settings = get_settings()
    shared_cache = Path(settings.cache_dir)
    answer_model = settings.model
    if use_llm is None:
        use_llm = settings.provider != "offline"
    questions = load_golden()
    if limit is not None:
        questions = questions[:limit]

    saved_cache = os.environ.get("KMS_CACHE_DIR")
    saved_model = os.environ.get("KMS_LLM_MODEL")
    import kms.llm as llm_mod

    saved_client = llm_mod._llm
    fns, db_paths, conns = _resolve(names, answers, dbs)
    captured: dict[str, dict[str, Any]] = {name: {} for name in names}
    scored: dict[str, dict] = {}
    try:
        for name in names:
            cold = _prepare_cold(out_dir / "cache" / _safe(name), shared_cache)
            _install(cold, answer_model)
            wrapped = _capture(fns[name], captured[name])
            scored[name] = _run_eval_limited(
                None,
                wrapped,
                questions,
                use_llm=bool(use_llm),
                shared_cache=shared_cache,
                judge_model=JUDGE_MODEL,
            )
            scored[name]["_cold"] = cold
        _install(shared_cache, JUDGE_MODEL)
        qualitative = _qualitative(
            names, questions, scored, captured, rubric_fn=rubric_fn, use_llm=bool(use_llm), seed=seed
        )
    finally:
        for conn in conns:
            conn.close()
        _restore_env(saved_cache, saved_model)
        llm_mod._llm = saved_client

    for name in names:
        _write_qa(out_dir / f"qa_{_safe(name)}.json", name, scored[name], db_paths.get(name), limit)
    dest = out_dir / "qualitative.json"
    _dump(dest, qualitative)
    return dest


def open_ro(path: Path) -> sqlite3.Connection:
    """Open a KMS database without creating journals or writing pages."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"compare DB not found: {path}")
    uri = "file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def presentation_order(qid: str, systems: list[str], seed: int) -> list[tuple[str, str]]:
    """Stable per-question shuffle. Returns (label, system) pairs."""
    rng = random.Random(f"{seed}:{qid}")
    names = list(systems)
    rng.shuffle(names)
    return [(_LABELS[i], name) for i, name in enumerate(names)]


def _resolve(names, answers, dbs):
    from kms.versions import load

    fns: dict[str, Callable] = {}
    db_paths: dict[str, Optional[Path]] = {}
    conns: list[sqlite3.Connection] = []
    try:
        for name in names:
            if answers is not None and name in answers:
                fns[name] = answers[name]
                raw = None if dbs is None else dbs.get(name)
                db_paths[name] = Path(raw) if raw else None
                continue
            path = Path((dbs or {}).get(name) or DEFAULT_DBS[name])
            conn = open_ro(path)
            conns.append(conn)
            mod = load(name)
            fns[name] = _bound_answer(mod.answer, conn)
            db_paths[name] = path
    except Exception:
        for conn in conns:
            conn.close()
        raise
    return fns, db_paths, conns


def _bound_answer(answer_fn, conn):
    def fn(question: str):
        return answer_fn(conn, question, log=False)

    return fn


def _capture(fn: Callable, box: dict) -> Callable:
    def wrapped(question: str):
        ans = fn(question)
        box[question] = ans
        return ans

    return wrapped


def _run_eval_limited(conn, fn, questions, *, use_llm: bool, shared_cache: Path, judge_model: str) -> dict:
    import kms.eval.run as ev

    orig_load = ev.load_golden
    orig_grade = ev._llm_grade

    def _load(path=None):
        return questions

    def _grade(cqs, items):
        _install(shared_cache, judge_model)
        return orig_grade(cqs, items)

    ev.load_golden = _load
    if use_llm:
        ev._llm_grade = _grade
    fd, name = tempfile.mkstemp(prefix="qa-eval-", suffix=".json")
    os.close(fd)
    dest = Path(name)
    try:
        return ev.run_eval(conn, fn, use_llm=use_llm, dest=dest)
    finally:
        ev.load_golden = orig_load
        ev._llm_grade = orig_grade
        dest.unlink(missing_ok=True)


def _install(cache_dir: Path, model: str | None) -> None:
    os.environ["KMS_CACHE_DIR"] = str(cache_dir)
    if model is not None:
        os.environ["KMS_LLM_MODEL"] = model
    import kms.llm as llm_mod

    llm_mod._llm = None


def _restore_env(cache: str | None, model: str | None) -> None:
    if cache is None:
        os.environ.pop("KMS_CACHE_DIR", None)
    else:
        os.environ["KMS_CACHE_DIR"] = cache
    if model is None:
        os.environ.pop("KMS_LLM_MODEL", None)
    else:
        os.environ["KMS_LLM_MODEL"] = model


def _prepare_cold(path: Path, shared: Path) -> Path:
    path = path.resolve()
    shared = shared.resolve()
    if path == shared or shared in path.parents or path in shared.parents:
        raise RuntimeError(f"cold cache must stay outside the shared judge cache: {path}")
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def _write_qa(path: Path, name: str, summary: dict, db: Path | None, limit: int | None) -> None:
    items = [_item(it) for it in summary["items"]]
    _stamp_citations(items, summary)
    body = {
        "db": _display(db),
        "answer_cache": _display(summary.get("_cold")),
        "n": summary["n"],
        "limit": limit,
        "latency": summary["latency"],
        "llm_calls": summary["llm_calls"],
        "rule": {
            "passed": summary["passed"],
            "pass_rate": summary["pass_rate"],
            "must_contain_rate": summary["must_contain_rate"],
            "citation_accuracy": summary["citation_accuracy"],
            "unknown_accuracy": summary["unknown_accuracy"],
            "positive_accuracy": summary["positive_accuracy"],
        },
        "llm": _llm_block(summary),
        "regression": check_regression(items),
        "by_type": _by_type(items),
        "items": items,
    }
    _dump(path, {
        "kind": "qa",
        "latency_mode": "cold",
        "sla_ms": SLA_MS,
        "judge_model": JUDGE_MODEL,
        "systems": {name: body},
    })
    summary["_items"] = items


def _stamp_citations(items: list[dict], summary: dict) -> None:
    box = summary.get("_box") or {}
    for it in items:
        it["citations"] = _citations(box.get(it["question"]))


def _item(it: dict) -> dict:
    return {
        "id": it["id"],
        "type": it["type"],
        "difficulty": it["difficulty"],
        "question": it["question"],
        "answer": it.get("answer"),
        "status": it.get("status"),
        "tier": it.get("tier"),
        "citations": [],
        "latency_ms": it.get("latency_ms"),
        "llm_calls": it.get("llm_calls"),
        "within_3s": bool(it.get("within_3s")),
        "passed": bool(it.get("passed")),
        "content_ok": bool(it.get("content_ok")),
        "must_contain_rate": it.get("must_contain_rate"),
        "citation_accuracy": it.get("citation_accuracy"),
        "llm_correct": it.get("llm_correct"),
        "llm_reason": it.get("llm_reason"),
        "error": it.get("error"),
    }


def _llm_block(summary: dict) -> dict:
    raw = dict(summary.get("llm") or {"used": False, "reason": "skipped"})
    raw["model"] = JUDGE_MODEL
    return raw


def _by_type(items: list[dict]) -> dict:
    out = {}
    for name in TYPES:
        group = [it for it in items if it["type"] == name]
        n = len(group)
        rule_passed = sum(1 for it in group if it.get("passed"))
        graded = [it for it in group if it.get("llm_correct") is not None]
        llm_correct = sum(1 for it in graded if it["llm_correct"] is True)
        latencies = [it["latency_ms"] for it in group if it.get("latency_ms") is not None]
        within = sum(1 for it in group if it.get("within_3s"))
        out[name] = {
            "n": n,
            "rule_passed": rule_passed,
            "rule_pass_rate": (rule_passed / n) if n else 0.0,
            "llm_correct": llm_correct,
            "llm_accuracy": (llm_correct / len(graded)) if graded else None,
            "p50_ms": _percentile(latencies, 0.5) if latencies else None,
            "within_3s_rate": (within / n) if n else None,
        }
    return out


def _qualitative(names, questions, scored, captured, *, rubric_fn, use_llm: bool, seed: int) -> dict:
    for name in names:
        scored[name]["_box"] = captured[name]
    # Re-stamp by rewriting items now that the box is attached. _write_qa
    # runs after this function in build(), and it reads _box. Attach before return
    # is enough if _write_qa happens after. Set the box first.
    rows = []
    by_id = {name: {it["id"]: it for it in scored[name]["items"]} for name in names}
    for cq in questions:
        order = presentation_order(cq["id"], names, seed)
        answers = {name: _answer_view(by_id[name][cq["id"]], captured[name].get(cq["question"])) for name in names}
        row = _one_rubric(cq, order, answers, rubric_fn=rubric_fn, use_llm=use_llm)
        rows.append(row)
    means = {}
    for name in names:
        buckets = {key: [] for key in RUBRIC_KEYS}
        for row in rows:
            scores = (row.get("scores") or {}).get(name)
            if not scores:
                continue
            for key in RUBRIC_KEYS:
                if scores.get(key) is not None:
                    buckets[key].append(scores[key])
        means[name] = {
            "n_scored": max((len(v) for v in buckets.values()), default=0),
            "mean": {key: (round(sum(v) / len(v), 3) if v else None) for key, v in buckets.items()},
        }
    wins = {name: 0 for name in names}
    draws = 0
    ungraded = 0
    for row in rows:
        winner = row.get("winner")
        if winner == "tie":
            draws += 1
        elif winner in wins:
            wins[winner] += 1
        else:
            ungraded += 1
    return {
        "kind": "qualitative",
        "judge_model": JUDGE_MODEL,
        "order_seed": seed,
        "rubric": RUBRIC,
        "systems": means,
        "head_to_head": {"wins": wins, "draws": draws, "ungraded": ungraded, "n": len(rows)},
        "items": rows,
        "examples": _examples(rows),
    }


def _one_rubric(cq, order, answers, *, rubric_fn, use_llm: bool) -> dict:
    base = {
        "id": cq["id"],
        "type": cq["type"],
        "difficulty": cq["difficulty"],
        "question": cq["question"],
        "presentation": [{"label": label, "system": name} for label, name in order],
        "winner_label": None,
        "winner": None,
        "reason": None,
        "scores": None,
        "answers": answers,
        "error": None,
    }
    try:
        if rubric_fn is not None:
            raw = rubric_fn(cq, order, answers)
        elif use_llm:
            raw = _llm_rubric(cq, order, answers)
        else:
            base["error"] = "not graded"
            return base
        scores = {}
        raw_scores = raw.get("scores") or {}
        for label, name in order:
            cell = raw_scores.get(label)
            if cell is None:
                cell = raw_scores.get(name)
            scores[name] = _clamp(cell) if cell else None
        winner_label, winner = _map_winner(raw.get("winner"), order)
    except Exception as exc:
        base["error"] = f"{type(exc).__name__}: {exc}"
        return base
    base.update(winner_label=winner_label, winner=winner, reason=raw.get("reason"), scores=scores)
    return base


def _llm_rubric(cq: dict, order: list[tuple[str, str]], answers: dict) -> dict:
    from kms.llm import get_llm

    labeled = []
    for label, name in order:
        view = answers[name]
        cites = [
            {"doc_id": c.get("doc_id"), "page": c.get("page"), "quote": (c.get("quote") or "")[:300]}
            for c in (view.get("citations") or [])[:4]
        ]
        labeled.append({"label": label, "status": view.get("status"), "answer": view.get("answer"), "citations": cites})
    user = json.dumps(
        {
            "question": cq["question"],
            "expected_answer": cq.get("expected_answer"),
            "source_quotes": [s.get("quote") for s in (cq.get("source") or [])],
            "answers": labeled,
        },
        ensure_ascii=False,
    )
    system = (
        "당신은 한국어 지식베이스 답변을 같은 기준으로 채점합니다. "
        "답은 A, B처럼 라벨만 보입니다. 어느 시스템인지, 라벨 순서로 점수를 주지 마세요. "
        "각 항목은 1점에서 5점이고 5가 가장 좋습니다. "
        "accuracy는 기준 답과 모순이 없고 묻는 값을 맞히는가, "
        "completeness는 조건·예외·단서를 보존하는가, "
        "citation은 인용 문구가 답의 주장을 뒷받침하는가, "
        "conciseness는 필요한 말만 하는가, "
        "unsupported는 근거에 없는 내용을 말하지 않았는가(5는 근거 없는 문장이 없음)입니다. "
        "winner는 더 나은 라벨이고, 차이가 없으면 tie입니다. reason은 한국어 한 문장입니다."
    )
    out = get_llm().complete_json(system, user, _RubricOut, max_tokens=700)
    return {
        "winner": out.winner,
        "reason": out.reason,
        "scores": {
            row.label: {
                "accuracy": row.accuracy,
                "completeness": row.completeness,
                "citation": row.citation,
                "conciseness": row.conciseness,
                "unsupported": row.unsupported,
            }
            for row in out.scores
        },
    }


def _answer_view(item: dict, raw: Any) -> dict:
    return {
        "answer": item.get("answer"),
        "status": item.get("status"),
        "tier": item.get("tier"),
        "citations": _citations(raw),
    }


def _citations(raw: Any) -> list[dict]:
    if isinstance(raw, Answer):
        cites = raw.citations
    elif isinstance(raw, dict):
        cites = raw.get("citations") or []
    else:
        return []
    out = []
    for cite in cites:
        data = cite.model_dump() if hasattr(cite, "model_dump") else dict(cite)
        out.append({
            "doc_id": data.get("doc_id"),
            "doc_title": data.get("doc_title"),
            "page": data.get("page"),
            "chunk_id": data.get("chunk_id"),
            "quote": data.get("quote"),
            "claim_id": data.get("claim_id"),
        })
    return out


def _clamp(cell: dict) -> dict:
    out = {}
    for key in RUBRIC_KEYS:
        value = int(cell[key])
        out[key] = min(5, max(1, value))
    return out


def _map_winner(raw, order: list[tuple[str, str]]) -> tuple[Optional[str], Optional[str]]:
    if raw is None:
        return None, None
    text = str(raw).strip()
    if text.lower() in {"tie", "draw", "무"}:
        return "tie", "tie"
    labels = {label: name for label, name in order}
    if text in labels:
        return text, labels[text]
    by_name = {name: label for label, name in order}
    if text in by_name:
        return by_name[text], text
    return text, None


def _examples(rows: list[dict]) -> dict:
    def margin(row: dict, winner: str) -> Optional[int]:
        scores = row.get("scores") or {}
        if not scores.get(winner):
            return None
        others = [sum(scores[name].values()) for name in scores if name != winner and scores.get(name)]
        if not others:
            return None
        return int(sum(scores[winner].values()) - max(others))

    def card(row: dict, side: str) -> dict:
        return {
            "id": row["id"],
            "type": row["type"],
            "question": row["question"],
            "reason": row.get("reason"),
            "margin": margin(row, side),
            "scores": row.get("scores"),
            "answers": row.get("answers"),
        }

    def top(side: str) -> list[dict]:
        chosen = [row for row in rows if row.get("winner") == side]
        chosen.sort(key=lambda row: margin(row, side) or 0, reverse=True)
        return [card(row, side) for row in chosen[:3]]

    return {"v2_better": top("v2"), "v1_better": top("v1")}


def _display(path: Path | None) -> Optional[str]:
    if path is None:
        return None
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return str(resolved)


def _safe(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name).strip("._")
    return cleaned or "system"


def _dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
