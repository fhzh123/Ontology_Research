"""Golden competency-question harness. Owner: Engineer_5.

`run_eval(conn, answer_fn)` scores `answer_fn(question) -> Answer` against
`golden_cqs.jsonl`. Default scoring is lexical and deterministic so the
pipeline finishes with no API key. Optional LLM judging runs only when
`use_llm=True` and a provider key is configured; a cache miss falls back
to the rule score.

Rule score, per item:
- must_contain: fraction of needles found in Answer.answer after whitespace
  is removed and ～〜∼：（） are folded (empty list → 1.0). Case stays sensitive.
- unknown items: content is correct only when Answer.status == "UNKNOWN".
  must_contain is ignored for the pass bit. If the item has no source,
  any citation drops citation accuracy to 0 (unsupported citation).
- other items: content is correct only when every needle hits and status is
  not UNKNOWN.
- citation accuracy: fraction of golden sources whose (doc_id, page) appears
  on some citation. Pass requires content correct AND citation accuracy 1.0.
- tier distribution is counted, not gated.

`conn` is the KMS connection from the contract. Scoring does not read it.
When a `chunk` table is present, the result adds `db_grounding`: how many
golden quotes are exact substrings of a chunk on the same doc_id and page.

Latency is measured around `answer_fn` only. Rule scoring and the optional
LLM judge stay outside the clock, so judge time never counts toward the
3 second SLA. `llm_calls` is copied from `Answer.trace["llm_calls"]` when
that key is present; older answers leave it null rather than zero.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional

from kms.config import get_settings
from kms.llm import OfflineCacheMiss, get_llm
from kms.models import Answer

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_cqs.jsonl"
TYPES = ("lookup", "time", "numeric", "procedure", "negative", "compare", "conflict", "unknown")
SLA_MS = 3000.0


def load_golden(path: Path | None = None) -> list[dict]:
    src = path or GOLDEN_PATH
    rows = []
    for line in src.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def run_eval(
    conn,
    answer_fn: Callable[[str], Any],
    *,
    use_llm: bool = False,
    dest: Path | None = None,
) -> dict:
    cqs = load_golden()
    items = []
    for cq in cqs:
        items.append(_score_one(cq, answer_fn))

    n = len(items)
    passed = sum(1 for it in items if it["passed"])
    needle_items = [it for it in items if it["n_needles"] > 0]
    unknown_items = [it for it in items if it["type"] == "unknown"]
    positive_items = [it for it in items if it["type"] != "unknown"]

    def _rate(group: list[dict], key: str = "passed") -> Optional[float]:
        if not group:
            return None
        return sum(1 for it in group if it[key]) / len(group)

    summary = {
        "n": n,
        "passed": passed,
        "pass_rate": (passed / n) if n else 0.0,
        "must_contain_rate": (
            sum(it["must_contain_rate"] for it in needle_items) / len(needle_items) if needle_items else None
        ),
        "unknown_accuracy": _rate(unknown_items, "content_ok"),
        "positive_accuracy": _rate(positive_items, "content_ok"),
        "citation_accuracy": (sum(it["citation_accuracy"] for it in items) / n) if n else 0.0,
        "tier_distribution": dict(Counter(it["tier"] for it in items)),
        "by_type": _group(items, "type", TYPES),
        "by_difficulty": _group(items, "difficulty"),
        "gates": {
            "positive_cq_pass_rate": _rate(positive_items),
            "unknown_cq_pass_rate": _rate(unknown_items),
            "target": 1.0,
        },
        "scoring": "rule",
        "llm_used": False,
        "db_grounding": _db_grounding(conn, cqs),
        "latency": _latency_summary(items),
        "llm_calls": _llm_calls_summary(items),
    }
    if use_llm:
        summary["llm"] = _llm_grade(cqs, items)
        summary["llm_used"] = bool(summary["llm"].get("used"))

    out = dest or (get_settings().out_dir / "eval" / "eval_result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {**summary, "items": items}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["result_path"] = str(out)
    summary["items"] = items
    return summary


_NORM_MAP = str.maketrans({"～": "~", "〜": "~", "∼": "~", "：": ":", "（": "(", "）": ")"})


def _norm(t: str) -> str:
    """Needles come from PDF text whose spacing is unreliable ('근로자의날'); compare whitespace-free."""
    return "".join(t.translate(_NORM_MAP).split())


def _score_one(cq: dict, answer_fn: Callable[[str], Any]) -> dict:
    base = {
        "id": cq["id"],
        "type": cq["type"],
        "difficulty": cq["difficulty"],
        "question": cq["question"],
        "tier": None,
        "status": None,
        "n_needles": len(cq.get("must_contain") or []),
        "must_contain_rate": 0.0,
        "must_contain_hits": [],
        "must_contain_misses": list(cq.get("must_contain") or []),
        "citation_accuracy": 0.0,
        "citation_matched": [],
        "citation_missing": [],
        "content_ok": False,
        "passed": False,
        "answer": None,
        "error": None,
        "latency_ms": None,
        "llm_calls": None,
        "within_3s": False,
    }
    t0 = time.perf_counter()
    try:
        raw = answer_fn(cq["question"])
    except Exception as exc:  # answer_fn failure is a failed item, not a harness crash
        base["latency_ms"] = _elapsed_ms(t0)
        base["error"] = f"{type(exc).__name__}: {exc}"
        return base
    elapsed = _elapsed_ms(t0)
    try:
        ans = _as_answer(raw, cq["question"])
    except Exception as exc:
        base["latency_ms"] = elapsed
        base["error"] = f"{type(exc).__name__}: {exc}"
        return base

    needles = list(cq.get("must_contain") or [])
    ans_norm = _norm(ans.answer or "")
    hits = [n for n in needles if _norm(n) in ans_norm]
    misses = [n for n in needles if n not in hits]
    mc_rate = 1.0 if not needles else len(hits) / len(needles)

    sources = [(s["doc_id"], int(s["page"])) for s in cq.get("source") or []]
    cited = {(c.doc_id, int(c.page)) for c in ans.citations}
    matched = [list(k) for k in sources if k in cited]
    missing = [list(k) for k in sources if k not in cited]
    if not sources:
        cit = 1.0 if len(ans.citations) == 0 else 0.0
    else:
        cit = len(matched) / len(sources)

    if cq["type"] == "unknown":
        content_ok = ans.status == "UNKNOWN"
    else:
        content_ok = mc_rate == 1.0 and ans.status != "UNKNOWN"

    base.update(
        tier=ans.tier,
        status=ans.status,
        must_contain_rate=mc_rate,
        must_contain_hits=hits,
        must_contain_misses=misses,
        citation_accuracy=cit,
        citation_matched=matched,
        citation_missing=missing,
        content_ok=content_ok,
        passed=bool(content_ok and cit == 1.0),
        answer=ans.answer,
        latency_ms=elapsed,
        llm_calls=_llm_calls_of(ans),
        within_3s=elapsed <= SLA_MS,
    )
    return base


def _elapsed_ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000.0, 3)


def _percentile(values: list[float], p: float) -> Optional[float]:
    """Linear percentile. Index is (n - 1) * p, interpolated between neighbors."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    idx = (len(ordered) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return round(ordered[lo] * (1 - frac) + ordered[hi] * frac, 3)


def _latency_summary(items: list[dict]) -> dict:
    values = [it["latency_ms"] for it in items if it.get("latency_ms") is not None]
    within = sum(1 for it in items if it.get("within_3s"))
    n = len(items)
    return {
        "n": len(values),
        "p50_ms": _percentile(values, 0.5),
        "p95_ms": _percentile(values, 0.95),
        "within_3s": within,
        "within_3s_rate": (within / n) if n else 0.0,
        "sla_ms": SLA_MS,
    }


def _llm_calls_of(ans: Answer) -> Optional[int]:
    trace = ans.trace if isinstance(ans.trace, dict) else {}
    if "llm_calls" not in trace or trace["llm_calls"] is None:
        return None
    return int(trace["llm_calls"])


def _llm_calls_summary(items: list[dict]) -> dict:
    known = [it["llm_calls"] for it in items if it.get("llm_calls") is not None]
    n = len(items)
    return {
        "total": int(sum(known)),
        "mean": (sum(known) / len(known)) if known else None,
        "missing": n - len(known),
    }


def _as_answer(raw: Any, question: str) -> Answer:
    if isinstance(raw, Answer):
        return raw
    if isinstance(raw, dict):
        raw = {**raw}
        raw.setdefault("question", question)
        return Answer.model_validate(raw)
    raise TypeError(f"answer_fn must return Answer or dict, got {type(raw).__name__}")


def _group(items: list[dict], key: str, order: tuple[str, ...] | None = None) -> dict:
    out = {}
    names = list(order) if order else sorted({it[key] for it in items})
    for name in names:
        group = [it for it in items if it[key] == name]
        if order is None and not group:
            continue
        n = len(group)
        passed = sum(1 for it in group if it["passed"])
        out[name] = {"n": n, "passed": passed, "pass_rate": passed / n if n else 0.0}
    return out


def _db_grounding(conn, cqs: list[dict]) -> Optional[dict]:
    if not isinstance(conn, sqlite3.Connection):
        return None
    try:
        rows = conn.execute("SELECT doc_id, page, text FROM chunk").fetchall()
    except sqlite3.Error:
        return None
    by_page: dict[tuple[str, int], list[str]] = {}
    for doc_id, page, text in rows:
        by_page.setdefault((doc_id, int(page)), []).append(text or "")
    total = 0
    grounded = 0
    missing = []
    for cq in cqs:
        for src in cq.get("source") or []:
            total += 1
            quote = src["quote"]
            blob = "\n".join(by_page.get((src["doc_id"], int(src["page"])), []))
            if quote and quote in blob:
                grounded += 1
            else:
                missing.append({"id": cq["id"], "doc_id": src["doc_id"], "page": src["page"]})
    return {
        "quotes": total,
        "grounded": grounded,
        "grounding_rate": (grounded / total) if total else None,
        "missing": missing,
    }


def _llm_grade(cqs: list[dict], items: list[dict]) -> dict:
    """Optional second opinion. Never replaces the rule score."""
    try:
        llm = get_llm()
        if llm.offline:
            return {"used": False, "reason": "offline"}
    except Exception as exc:
        return {"used": False, "reason": f"{type(exc).__name__}: {exc}"}

    system = (
        "You grade a Korean securities KMS answer against a golden competency question. "
        "Return JSON with keys correct (bool) and reason (short Korean). "
        "correct is true only when the answer entails expected_answer and does not contradict the quotes."
    )
    graded = 0
    agreed = 0
    llm_passed = 0
    try:
        for cq, it in zip(cqs, items):
            user = json.dumps(
                {
                    "question": cq["question"],
                    "expected_answer": cq["expected_answer"],
                    "must_contain": cq.get("must_contain") or [],
                    "status": it.get("status"),
                    "answer": it.get("answer"),
                },
                ensure_ascii=False,
            )
            try:
                raw = llm.complete_text(system, user, max_tokens=400)
            except OfflineCacheMiss:
                return {"used": graded > 0, "reason": "offline_cache_miss", "graded": graded, "agreed_with_rule": agreed}
            graded += 1
            correct = '"correct": true' in raw.replace(" ", "").lower() or '"correct":true' in raw.replace(" ", "").lower()
            it["llm_correct"] = correct
            m = re.search(r'"reason"\s*:\s*"([^"]*)', raw)
            it["llm_reason"] = m.group(1) if m else raw[:200]
            llm_passed += int(correct)
            if correct == it["passed"]:
                agreed += 1
    except Exception as exc:
        return {"used": False, "reason": f"{type(exc).__name__}: {exc}", "graded": graded}
    return {"used": True, "graded": graded, "agreed_with_rule": agreed, "passed": llm_passed,
            "pass_rate": llm_passed / graded if graded else None}
