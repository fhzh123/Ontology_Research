# v2: started as a copy of kms/v1 — being rewritten per TASKS/V2_*.md. Do not import kms.v1 from here.
"""3-Tier deterministic-first query router. Owner: Manager.

T1-facts     : entity linking -> ontology facts (claims + provenance) via kms.store.tier1
T2-sql       : read-only Text-to-SQL over the semantic views only (v_*), validated
T3-retrieval : FTS (trigram) span retrieval over chunks, cited extractive/LLM answer
Every answer carries citations (doc, page, quote). No evidence -> status UNKNOWN.
"""
from __future__ import annotations
import time
import os

import json
import re
import sqlite3
from typing import Optional

from pydantic import BaseModel, Field

from kms.llm import OfflineCacheMiss, get_llm
from kms.models import Answer, Citation

MAX_FACTS = 60
MAX_CHUNKS = 8


# ───────── LLM I/O contracts ─────────
class _Judged(BaseModel):
    sufficient: bool = Field(description="true only if the evidence directly answers the question")
    status: str = Field(description="OK | UNKNOWN | CONFLICT | PARTIAL")
    answer: str = Field(description="Korean answer. Mention conditions (단서) verbatim. Cite like [E3].")
    used_evidence: list[str] = Field(default_factory=list, description="ids like E1, E3 actually used")


class _SQLPlan(BaseModel):
    sql: str = Field(description="ONE read-only SELECT over the listed views only, with LIMIT <= 50")
    rationale: str = ""


ANSWER_SYS = (
    "너는 사내 문서 KMS의 답변기다. 아래 근거(Evidence)만 사용해 한국어로 답한다. 근거에 없는 내용은 추측하지 않는다. "
    "근거가 질문에 직접 답하지 못하면 sufficient=false. 서로 다른 값이 충돌하면 status=CONFLICT로 두 값을 모두 출처와 함께 제시. "
    "부정 답변('불가')은 근거가 명시적으로 불가/제외라고 할 때만. 단서·예외(단, ※)는 반드시 함께 전달. 답변 안에 [E번호]로 인용."
)


# ───────── helpers ─────────
def _doc_titles(conn) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT doc_id, title FROM document")}


def _chunk_page(conn, chunk_id: str) -> int:
    r = conn.execute("SELECT page FROM chunk WHERE chunk_id=?", (chunk_id,)).fetchone()
    return r[0] if r else 0


def _terms(q: str) -> list[str]:
    toks = re.findall(r"[0-9A-Za-z가-힣]+", q)
    stop = {"무엇", "어떻게", "얼마", "인가요", "인가", "있나요", "되나요", "알려줘", "알려주세요", "뭐야", "가능한가요"}
    out = []
    for t in toks:
        t = re.sub(r"(은|는|이|가|을|를|의|에|에서|으로|로|와|과|도|만|요|까지|부터)$", "", t)
        if len(t) >= 2 and t not in stop:
            out.append(t)
    return out


def retrieve_chunks(conn, question: str, k: int = MAX_CHUNKS) -> list[dict]:
    """FTS5 trigram for terms >=3 chars, LIKE for 2-char terms; score = matched-term count."""
    terms = _terms(question)
    if not terms:
        return []
    scores: dict[str, float] = {}
    long_terms = [t for t in terms if len(t) >= 3]
    if long_terms:
        match = " OR ".join(f'"{t}"' for t in long_terms)
        try:
            for i, (cid,) in enumerate(conn.execute(
                "SELECT chunk_id FROM chunk_fts WHERE chunk_fts MATCH ? ORDER BY bm25(chunk_fts) LIMIT 60", (match,),
            )):
                scores[cid] = scores.get(cid, 0) + 2.0 - i / 60  # bm25 rank bonus
        except sqlite3.OperationalError:
            pass
    for t in terms:
        w = 1.0 if len(t) >= 3 else 0.6
        for (cid,) in conn.execute("SELECT chunk_id FROM chunk WHERE text LIKE ? LIMIT 200", (f"%{t}%",)):
            scores[cid] = scores.get(cid, 0) + w
    top = sorted(scores.items(), key=lambda x: -x[1])[:k]
    rows = []
    for cid, s in top:
        r = conn.execute("SELECT chunk_id, doc_id, page, kind, section_path, text FROM chunk WHERE chunk_id=?", (cid,)).fetchone()
        if r:
            rows.append({"chunk_id": r[0], "doc_id": r[1], "page": r[2], "kind": r[3], "section_path": r[4], "text": r[5], "score": round(s, 3)})
    return rows


def _best_quote(text: str, terms: list[str], width: int = 220) -> str:
    pos = [text.find(t) for t in terms if t in text]
    if not pos:
        return text[:width]
    p = max(0, min(pos) - 40)
    return text[p:p + width]


# ───────── tiers ─────────
def _tier1_evidence(conn, question: str) -> tuple[list[dict], list[dict]]:
    try:
        from kms.store import tier1
    except ImportError:
        return [], []
    ents = tier1.find_entities(conn, question)[:4]
    facts: list[dict] = []
    for e in ents:
        facts.extend(tier1.facts(conn, e["entity_id"]))
    return ents, facts[:MAX_FACTS]


def _fact_line(f: dict) -> str:
    obj = f.get("object_label") or f.get("value_text") or ""
    unit = f.get("unit") or ""
    scope = f" (범위: {f['scope']})" if f.get("scope") else ""
    cond = f" [단서: {f['condition_text']}]" if f.get("condition_text") else ""
    st = f" <{f['status']}>" if f.get("status") and f["status"] != "ACTIVE" else ""
    inh = f" (상속: {f['inherited_from']})" if f.get("inherited_from") else ""
    return f"{f.get('subject_label')} — {f.get('property') or f.get('prop_id')} → {obj}{unit}{scope}{cond}{st}{inh}"


def _fact_citations(f: dict, titles: dict) -> list[Citation]:
    out = []
    for p in f.get("sources", [])[:3]:
        out.append(Citation(doc_id=p["doc_id"], doc_title=titles.get(p["doc_id"], p["doc_id"]), page=p.get("page", 0),
                            chunk_id=p["chunk_id"], quote=p["quote"], claim_id=f.get("claim_id")))
    return out


def _judge(question: str, evidence: list[tuple[str, str]]) -> Optional[_Judged]:
    llm = get_llm()
    ev = "\n".join(f"[{eid}] {txt}" for eid, txt in evidence)
    try:
        return llm.complete_json(ANSWER_SYS, f"질문: {question}\n\nEvidence:\n{ev}", _Judged, max_tokens=2500)
    except (OfflineCacheMiss, ValueError):
        return None


def _validate_sql(sql: str, views: set[str]) -> Optional[str]:
    s = sql.strip().rstrip(";")
    if ";" in s or not re.match(r"(?is)^\s*(select|with)\b", s):
        return "only a single SELECT is allowed"
    if re.search(r"(?i)\b(insert|update|delete|drop|alter|attach|pragma|create|replace)\b", s):
        return "write keyword"
    used = set(re.findall(r"(?i)\b(?:from|join)\s+([A-Za-z_][A-Za-z0-9_]*)", s))
    bad = [u for u in used if u not in views]
    if bad:
        return f"non-semantic tables used: {bad}"
    return None


def _tier2(conn, question: str) -> Optional[tuple[str, list[dict]]]:
    try:
        from kms.store import tier1
    except ImportError:
        return None
    views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'v\\_%' ESCAPE '\\'")}
    if not views:
        return None
    llm = get_llm()
    schema = tier1.describe_schema(conn)
    sys = ("You write SQLite SELECT queries over a Korean securities KMS semantic layer. Use ONLY these views. "
           "Prefer LIKE '%키워드%' matching on label columns. Always include provenance columns (doc_ids, pages) if present.\n" + schema)
    err = None
    for _ in range(2):
        try:
            plan = llm.complete_json(sys, f"Question: {question}" + (f"\nPrevious error: {err}" if err else ""), _SQLPlan, max_tokens=1200)
        except (OfflineCacheMiss, ValueError):
            return None
        err = _validate_sql(plan.sql, views)
        if err:
            continue
        sql = plan.sql.strip().rstrip(";")
        if not re.search(r"(?i)\blimit\b", sql):
            sql += " LIMIT 50"
        try:
            cur = conn.execute(sql)
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchmany(50)]
            return sql, rows
        except sqlite3.Error as e:
            err = str(e)
    return None


# ───────── main entry ─────────
# ───────── v2: collect once, one LLM call, verify ─────────
BUDGET_CHARS = int(os.getenv("KMS_V2_BUDGET_CHARS") or 8000)
DEADLINE_S = float(os.getenv("KMS_V2_DEADLINE_S") or 2.7)   # LLM call timeout; total SLA is 3.0s


class _V2Out(BaseModel):
    status: str = Field(description="OK | UNKNOWN | CONFLICT | PARTIAL")
    answer: str = Field(description="한국어 답변. 단서(단, ※)는 원문대로. 문장마다 [E번호]로 인용.")
    used: list[str] = Field(default_factory=list, description="실제로 사용한 근거 id 목록, 예: [\"E1\",\"E4\"]")


V2_SYS = (
    "너는 사내 문서 KMS의 답변기다. 주어진 근거(E번호)만 사용해 한국어로 답한다. "
    "답은 핵심만 최대 3문장(목록이면 최대 5줄), 질문이 묻지 않은 부가정보는 쓰지 않는다. "
    "근거에 없으면 추측하지 말고 status=UNKNOWN. 일부만 답할 수 있으면 PARTIAL. "
    "근거끼리 값이 다르면 status=CONFLICT로 두 값을 출처와 함께 제시. "
    "'불가'는 근거가 명시적으로 불가·제외라고 할 때만. 단서·예외(단, ※)는 반드시 함께 전달. "
    "답변 문장마다 [E번호]를 붙이고 used에 사용한 id를 모두 넣는다."
)


def _collect_items(conn, question: str) -> tuple[list[dict], dict]:
    """Ordered evidence items: {kind, text, doc_id, page, chunk_id, quote, claim_id}.

    Uses kms.v2.evidence (E2) and kms.v2.retrieve (E3) when present; until then falls back to
    tier1 facts + this module's FTS retrieval so the pipeline runs end to end.
    """
    src: dict = {}
    items: list[dict] = []
    try:
        from kms.v2.evidence import collect_evidence  # E2
        import dataclasses
        pack = collect_evidence(conn, question, budget_chars=int(BUDGET_CHARS * 0.55))  # rest for chunks
        items.extend(dataclasses.asdict(it) for it in pack.items)
        src["facts_ms"] = round(pack.ms, 1)
        src["facts"] = "v2.evidence"
    except ImportError:
        _, facts = _tier1_evidence(conn, question)
        for f in facts:
            for p in (f.get("sources") or [])[:1]:
                items.append({"kind": "fact", "text": _fact_line(f), "doc_id": p["doc_id"], "page": p.get("page", 0),
                              "chunk_id": p["chunk_id"], "quote": p["quote"], "claim_id": f.get("claim_id")})
        src["facts"] = "tier1(fallback)"
    try:
        from kms.v2.retrieve import retrieve  # E3
        chunks = retrieve(conn, question, k=MAX_CHUNKS)
        src["chunks"] = "v2.retrieve"
    except ImportError:
        chunks = retrieve_chunks(conn, question)
        src["chunks"] = "fts(fallback)"
    for c in chunks:
        text = c.get("text") or ""
        items.append({"kind": "chunk", "text": text, "doc_id": c["doc_id"], "page": c.get("page", 0),
                      "chunk_id": c["chunk_id"], "quote": c.get("quote") or text[:200], "claim_id": None})
    return items, src


def _pack(items: list[dict]) -> list[dict]:
    """Dedup by claim_id/chunk_id, assign E-ids, stop at the char budget."""
    seen, out, used = set(), [], 0
    for it in items:
        key = it.get("claim_id") or ("chunk", it["chunk_id"], it["text"][:40])
        if key in seen:
            continue
        line = it["text"].replace("\n", " ")
        if it["kind"] == "chunk":
            line = line[:1200]
        if used + len(line) > BUDGET_CHARS and out:
            break
        seen.add(key)
        used += len(line)
        out.append(it | {"eid": f"E{len(out) + 1}", "line": line})
    return out


def _call_llm(question: str, ev: list[dict]) -> tuple[Optional[_V2Out], str]:
    llm = get_llm()
    user = f"질문: {question}\n\n근거:\n" + "\n".join(
        f"[{e['eid']}] ({e['doc_id']} p.{e['page']}) {e['line']}" for e in ev)
    kw = {"max_tokens": 450}    # output length dominates latency (~180 tok/s after ~1s TTFT)
    try:
        import inspect
        params = inspect.signature(llm.complete_json).parameters
        if "fast" in params:          # E8: thinking off, no retries, timeout
            kw["fast"] = True
            if "timeout" in params:
                kw["timeout"] = DEADLINE_S
        if "retries" in params:
            kw["retries"] = 0
        return llm.complete_json(V2_SYS, user, _V2Out, **kw), ""
    except OfflineCacheMiss:
        return None, "offline"
    except Exception as e:  # timeout or API error: no retry in the sync path
        name = type(e).__name__
        return None, "timeout" if "imeout" in name else f"error:{name}"


def _verify(out: _V2Out, ev: list[dict], conn) -> tuple[list[dict], list[str]]:
    """Keep only cited E-ids that exist and whose quote is really in the source chunk."""
    by_id = {e["eid"]: e for e in ev}
    cited = set(re.findall(r"\[(E\d+)\]", out.answer)) | set(out.used or [])
    ok, bad = [], []
    for eid in sorted(cited, key=lambda x: int(x[1:])):
        e = by_id.get(eid)
        if not e:
            bad.append(eid); continue
        if not e.get("chunk_id"):      # aggregate view row: context only, not a citable span
            continue
        row = conn.execute("SELECT text FROM chunk WHERE chunk_id=?", (e["chunk_id"],)).fetchone()
        q = (e.get("quote") or "").strip()
        if row and q and q[:80] in row[0]:
            ok.append(e)
        else:
            bad.append(eid)
    return ok, bad


def answer(conn: sqlite3.Connection, question: str, log: bool = True) -> Answer:
    t0 = time.perf_counter()
    trace: dict = {"version": "v2", "stages_ms": {}, "llm_calls": 0}
    lap = lambda k, t: trace["stages_ms"].__setitem__(k, round((time.perf_counter() - t) * 1000, 1))  # noqa: E731

    t = time.perf_counter()
    titles = _doc_titles(conn)
    items, trace["sources"] = _collect_items(conn, question)
    ev = _pack(items)
    lap("collect", t)
    trace["evidence"] = {"items": len(ev), "chars": sum(len(e["line"]) for e in ev),
                         "chunk_ids": [e["chunk_id"] for e in ev if e.get("chunk_id")],
                         "claim_ids": [e["claim_id"] for e in ev if e.get("claim_id")]}   # for F2/F5 attribution

    if not ev:
        a = Answer(question=question, answer="문서에서 근거를 찾지 못했습니다.", status="UNKNOWN", tier="v2", trace=trace)
    else:
        t = time.perf_counter()
        out, err = _call_llm(question, ev)
        trace["llm_calls"] = 1
        lap("llm", t)
        if out is None:
            top = ev[0]
            msg = {"timeout": "응답 시간 초과로 근거만 제시합니다.", "offline": "오프라인 모드: 가장 관련 높은 근거입니다."}.get(
                err, f"답변 생성 실패({err}). 가장 관련 높은 근거입니다.")
            a = Answer(question=question, answer=f"{msg} {top['line'][:300]} [{top['eid']}]", status="PARTIAL",
                       tier="v2", citations=[_cite(top, titles)], trace=trace | {"llm_error": err})
        else:
            t = time.perf_counter()
            ok, bad = _verify(out, ev, conn)
            lap("verify", t)
            status = out.status if out.status in ("OK", "UNKNOWN", "CONFLICT", "PARTIAL") else "PARTIAL"
            if status in ("OK", "CONFLICT") and (bad or not ok):
                status = "PARTIAL"      # unverifiable citation → downgrade, never re-call
            trace["citations"] = {"verified": [e["eid"] for e in ok], "dropped": bad}
            a = Answer(question=question, answer=out.answer, status=status, tier="v2",
                       citations=[_cite(e, titles) for e in ok], trace=trace)
    a.trace["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    if log:
        _log_answer(conn, a)
    return a


def _cite(e: dict, titles: dict) -> Citation:
    return Citation(doc_id=e["doc_id"], doc_title=titles.get(e["doc_id"], e["doc_id"]), page=e.get("page") or 0,
                    chunk_id=e["chunk_id"], quote=(e.get("quote") or "")[:300], claim_id=e.get("claim_id"))


def _log_answer(conn, a: Answer) -> None:
    try:
        conn.execute(
            "INSERT INTO qa_log(question, tier, sql, answer, citations_json, trace_json) VALUES (?,?,?,?,?,?)",
            (a.question, a.tier, a.sql, a.answer, json.dumps([c.model_dump() for c in a.citations], ensure_ascii=False),
             json.dumps(a.trace | {"status": a.status}, ensure_ascii=False, default=str)),
        )
    except sqlite3.Error:
        pass
