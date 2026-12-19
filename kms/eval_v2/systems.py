"""System adapters and the Offline/Online runner. Owner: Engineer_5.

v1, v2 and rag are loaded through `kms.versions.load`. v1 answers from the
v1_full database, v2 and rag from v2_full. Every database is opened read-only.
rag is the chunk baseline: it is pointed at v2_full and its own code reads the
chunk path, not a second ontology build.

Offline sets `KMS_V2_DEADLINE_S=60` before the router is imported or reloaded.
Online uses the operating deadline of 2.7 seconds. v1 has no deadline, so it
is answered once and the records are copied to the other regime.

Answer latency uses a cold cache directory per system and regime. A rerun
skips qids already present in the output file. `HttpSystem` is the slot for a
company endpoint; the URL is supplied by the caller.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote

from kms.config import REPO_ROOT, get_settings
from kms.models import Answer, Citation

SYSTEMS = ("v1", "v2", "rag")
REGIMES = ("offline", "online")
OFFLINE_DEADLINE_S = 60.0
ONLINE_DEADLINE_S = 2.7


def default_db(system: str) -> Path:
    folder = "v1_full" if system == "v1" else "v2_full"
    return REPO_ROOT / "out" / folder / "kms.db"


def open_ro(path: Path) -> sqlite3.Connection:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"system DB not found: {path}")
    uri = "file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def configure_regime(regime: str) -> float:
    """Set the v2/rag LLM deadline and reload modules that captured it at import."""
    if regime not in REGIMES:
        raise ValueError(f"regime must be offline or online, got {regime!r}")
    deadline = OFFLINE_DEADLINE_S if regime == "offline" else ONLINE_DEADLINE_S
    os.environ["KMS_V2_DEADLINE_S"] = str(int(deadline) if deadline == int(deadline) else deadline)
    for name in ("kms.v2.router", "kms.baselines.rag", "kms.v2"):
        mod = sys.modules.get(name)
        if mod is not None:
            importlib.reload(mod)
    return deadline


def run_system(
    system: str,
    regime: str,
    dataset_path: Path,
    out_dir: Path,
    *,
    db_path: Path | None = None,
    answer_fn: Callable[[str], Any] | None = None,
    limit: int | None = None,
    resume: bool = True,
) -> Path:
    """Answer dataset questions and append `runs/<system>_<regime>.jsonl`."""
    if regime not in REGIMES:
        raise ValueError(f"regime must be offline or online, got {regime!r}")
    out_dir = Path(out_dir)
    questions = _load_questions(dataset_path, limit)
    dest = out_dir / "runs" / f"{system}_{regime}.jsonl"
    dest.parent.mkdir(parents=True, exist_ok=True)

    if system == "v1" and resume:
        copied = _copy_v1(regime, questions, out_dir, resume=resume)
        if copied is not None:
            return copied

    done = _existing_qids(dest) if resume and dest.exists() else set()
    if not resume and dest.exists():
        dest.unlink()
        done = set()

    pending = [q for q in questions if q["qid"] not in done]
    if not pending:
        if system == "v1":
            _mirror_v1(regime, dest, out_dir)
        return dest

    conn = None
    saved = _save_runtime()
    shared_cache = Path(get_settings().cache_dir)
    try:
        configure_regime(regime)
        if answer_fn is None:
            db = Path(db_path) if db_path is not None else default_db(system)
            conn = open_ro(db)
            answer_fn = _bind(system, conn)
        _install_cold(out_dir / "cache" / f"{system}_{regime}", shared_cache)
        with dest.open("a", encoding="utf-8") as fh:
            for item in pending:
                fh.write(json.dumps(_answer_one(item, system, regime, answer_fn), ensure_ascii=False) + "\n")
                fh.flush()
    finally:
        if conn is not None:
            conn.close()
        _restore_runtime(saved)

    if system == "v1":
        _mirror_v1(regime, dest, out_dir)
    return dest


class HttpSystem:
    """POST one question to a company endpoint and map the JSON onto an answer.

    `field_map` keys are `question`, `answer`, `status`, and `citations`.
    Values are request field names or dotted response paths. Missing status
    becomes OK. The HTTP timeout is not the 3 second SLA.
    """

    def __init__(self, url: str, field_map: dict | None = None, timeout: float = 30.0, headers: dict | None = None):
        self.url = url
        self.field_map = field_map or {
            "question": "question",
            "answer": "answer",
            "status": "status",
            "citations": "citations",
        }
        self.timeout = timeout
        self.headers = dict(headers or {})

    def __call__(self, question: str) -> Answer:
        key = self.field_map.get("question", "question")
        body = json.dumps({key: question}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", **self.headers}
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError:
            raise
        if not isinstance(payload, dict):
            raise TypeError("company endpoint must return a JSON object")
        answer = _dig(payload, self.field_map.get("answer", "answer"))
        status = _dig(payload, self.field_map.get("status", "status"))
        cites = _dig(payload, self.field_map.get("citations", "citations")) or []
        return Answer(
            question=question,
            answer="" if answer is None else str(answer),
            status=status if status in ("OK", "UNKNOWN", "CONFLICT", "PARTIAL") else "OK",
            tier="company",
            citations=[_citation(c) for c in cites],
        )


def _bind(system: str, conn: sqlite3.Connection) -> Callable[[str], Any]:
    from kms.versions import load

    answer = load(system).answer

    def fn(question: str):
        return answer(conn, question, log=False)

    return fn


def _answer_one(item: dict, system: str, regime: str, answer_fn: Callable[[str], Any]) -> dict:
    t0 = time.perf_counter()
    error = None
    raw = None
    try:
        raw = answer_fn(item["question"])
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    latency = round((time.perf_counter() - t0) * 1000.0, 3)
    ans = _as_answer(raw, item["question"]) if error is None else None
    trace = ans.trace if ans is not None and isinstance(ans.trace, dict) else {}
    timeout = trace.get("llm_error") == "timeout"
    return {
        "qid": item["qid"],
        "system": system,
        "regime": regime,
        "answer": None if ans is None else ans.answer,
        "status": None if ans is None else ans.status,
        "citations": [] if ans is None else [_cite_out(c) for c in ans.citations],
        "latency_ms": latency,
        "timeout": timeout,
        "error": error,
        "trace": {
            "evidence_chunk_ids": _chunk_ids(ans, trace),
            "evidence_claim_ids": _claim_ids(ans, trace),
            "raw": trace,
        },
    }


def _as_answer(raw: Any, question: str) -> Answer:
    if isinstance(raw, Answer):
        return raw
    if isinstance(raw, dict):
        data = {**raw}
        data.setdefault("question", question)
        data.setdefault("tier", "company")
        return Answer.model_validate(data)
    raise TypeError(f"answer_fn must return Answer or dict, got {type(raw).__name__}")


def _cite_out(cite: Citation) -> dict:
    return {"chunk_id": cite.chunk_id, "doc_id": cite.doc_id, "page": cite.page, "quote": cite.quote}


def _citation(raw: Any) -> Citation:
    if isinstance(raw, Citation):
        return raw
    data = dict(raw)
    data.setdefault("doc_title", data.get("doc_id") or "")
    data.setdefault("chunk_id", "")
    data.setdefault("quote", "")
    data.setdefault("page", 0)
    return Citation.model_validate(data)


def _chunk_ids(ans: Optional[Answer], trace: dict) -> list[str]:
    evidence = trace.get("evidence") if isinstance(trace.get("evidence"), dict) else {}
    ids = list(evidence.get("chunk_ids") or trace.get("chunks") or [])
    if ans is not None:
        ids.extend(c.chunk_id for c in ans.citations if c.chunk_id)
    return _unique(ids)


def _claim_ids(ans: Optional[Answer], trace: dict) -> list[str]:
    evidence = trace.get("evidence") if isinstance(trace.get("evidence"), dict) else {}
    ids = list(evidence.get("claim_ids") or [])
    if ans is not None:
        ids.extend(c.claim_id for c in ans.citations if c.claim_id)
    return _unique(ids)


def _unique(ids: list) -> list[str]:
    seen = []
    for item in ids:
        if item and item not in seen:
            seen.append(item)
    return seen


def _load_questions(path: Path, limit: int | None) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    if limit is not None:
        rows = rows[:limit]
    return rows


def _existing_qids(path: Path) -> set[str]:
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        found.add(json.loads(line)["qid"])
    return found


def _copy_v1(regime: str, questions: list[dict], out_dir: Path, *, resume: bool) -> Optional[Path]:
    """If the other v1 regime already has every requested qid, copy it and do not answer again."""
    other = "online" if regime == "offline" else "offline"
    src = out_dir / "runs" / f"v1_{other}.jsonl"
    dest = out_dir / "runs" / f"v1_{regime}.jsonl"
    if not src.exists():
        return None
    have = _existing_qids(src)
    need = {q["qid"] for q in questions}
    if not need <= have:
        return None
    if resume and dest.exists() and need <= _existing_qids(dest):
        return dest
    rows = []
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["qid"] in need:
            row = {**row, "regime": regime}
            rows.append(row)
    dest.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return dest


def _mirror_v1(regime: str, dest: Path, out_dir: Path) -> None:
    other = "online" if regime == "offline" else "offline"
    mirror = out_dir / "runs" / f"v1_{other}.jsonl"
    rows = []
    for line in dest.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows.append({**row, "regime": other})
    mirror.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _save_runtime() -> dict:
    import kms.llm as llm_mod

    return {
        "cache": os.environ.get("KMS_CACHE_DIR"),
        "deadline": os.environ.get("KMS_V2_DEADLINE_S"),
        "client": llm_mod._llm,
    }


def _restore_runtime(saved: dict) -> None:
    import kms.llm as llm_mod

    if saved["cache"] is None:
        os.environ.pop("KMS_CACHE_DIR", None)
    else:
        os.environ["KMS_CACHE_DIR"] = saved["cache"]
    if saved["deadline"] is None:
        os.environ.pop("KMS_V2_DEADLINE_S", None)
    else:
        os.environ["KMS_V2_DEADLINE_S"] = saved["deadline"]
    llm_mod._llm = saved["client"]
    # The router captured the deadline at import. Reload so it matches the restored env.
    deadline = saved["deadline"] or "2.7"
    os.environ["KMS_V2_DEADLINE_S"] = str(deadline)
    for name in ("kms.v2.router", "kms.baselines.rag", "kms.v2"):
        mod = sys.modules.get(name)
        if mod is not None:
            importlib.reload(mod)
    if saved["deadline"] is None:
        os.environ.pop("KMS_V2_DEADLINE_S", None)


def _install_cold(path: Path, shared: Path) -> None:
    import kms.llm as llm_mod

    shared = Path(shared).resolve()
    cold = path.resolve()
    if cold == shared or shared in cold.parents or cold in shared.parents:
        raise RuntimeError(f"cold cache must stay outside the shared cache: {cold}")
    if cold.exists():
        shutil.rmtree(cold)
    cold.mkdir(parents=True)
    os.environ["KMS_CACHE_DIR"] = str(cold)
    llm_mod._llm = None


def _dig(obj: Any, path: str) -> Any:
    cur = obj
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur
