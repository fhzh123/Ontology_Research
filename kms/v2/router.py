# v2: started as a copy of kms/v1 — being rewritten per TASKS/V2_*.md. Do not import kms.v1 from here.
"""3-Tier deterministic-first query router. Owner: Manager.

T1-facts     : entity linking -> ontology facts (claims + provenance) via kms.store.tier1
T2-sql       : read-only Text-to-SQL over the semantic views only (v_*), validated
T3-retrieval : FTS (trigram) span retrieval over chunks, cited extractive/LLM answer
Every answer carries citations (doc, page, quote). No evidence -> status UNKNOWN.
"""
from __future__ import annotations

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
    "너는 증권사 KMS의 답변기다. 아래 근거(Evidence)만 사용해 한국어로 답한다. 근거에 없는 내용은 추측하지 않는다. "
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
def answer(conn: sqlite3.Connection, question: str, log: bool = True) -> Answer:
    titles = _doc_titles(conn)
    trace: dict = {"tiers_tried": []}
    terms = _terms(question)

    # T1 — ontology facts
    ents, facts = _tier1_evidence(conn, question)
    trace["entities"] = [e.get("entity_id") for e in ents]
    trace["tiers_tried"].append("T1")
    if facts:
        evidence = [(f"E{i+1}", _fact_line(f)) for i, f in enumerate(facts)]
        j = _judge(question, evidence)
        if j and j.sufficient:
            used = {int(e[1:]) - 1 for e in j.used_evidence if e[1:].isdigit()} or set(range(len(facts)))
            cits = [c for i in sorted(used) if i < len(facts) for c in _fact_citations(facts[i], titles)]
            return _finish(conn, Answer(question=question, answer=j.answer, status=_status(j.status), tier="T1-facts",
                                        citations=cits, trace=trace | {"facts": [ev for _, ev in evidence]}), log)
        if j is None and get_llm().offline:
            # deterministic offline answer: list matching facts (filter by question terms)
            # rank by question terms found outside the subject label (i.e. in property/value/scope)
            ent_words = {w for e in ents for w in _terms(e.get("label", ""))}
            qterms = [t for t in terms if t not in ent_words and not any(t in w or w in t for w in ent_words)]
            def _score(f):
                line = _fact_line(f).split("—", 1)[-1]
                return sum(1 for t in qterms if t in line or t[:2] in line)
            ranked = sorted(((sc, f) for f in facts if (sc := _score(f)) > 0), key=lambda x: -x[0])
            rel = [f for _, f in ranked][:8]
            if rel:
                body = "\n".join(f"- {_fact_line(f)}" for f in rel)
                cits = [c for f in rel for c in _fact_citations(f, titles)]
                return _finish(conn, Answer(question=question, answer=f"[offline·온톨로지 사실]\n{body}", status="PARTIAL",
                                            tier="T1-facts", citations=cits, trace=trace), log)

    # T2 — Text-to-SQL over semantic views
    trace["tiers_tried"].append("T2")
    t2 = _tier2(conn, question)
    if t2 and t2[1]:
        sql, rows = t2
        evidence = [(f"E{i+1}", json.dumps(r, ensure_ascii=False)) for i, r in enumerate(rows)]
        j = _judge(question, evidence)
        if j and j.sufficient:
            cits = _cits_from_rows(conn, rows, titles)
            return _finish(conn, Answer(question=question, answer=j.answer, status=_status(j.status), tier="T2-sql",
                                        sql=sql, citations=cits, trace=trace | {"rows": rows[:20]}), log)
        trace["t2_sql"] = sql

    # T3 — span retrieval
    trace["tiers_tried"].append("T3")
    chunks = retrieve_chunks(conn, question)
    trace["chunks"] = [c["chunk_id"] for c in chunks]
    if not chunks:
        return _finish(conn, Answer(question=question, answer="등록된 문서에서 근거를 찾지 못했습니다.", status="UNKNOWN",
                                    tier="T3-retrieval", trace=trace), log)
    evidence = [(f"E{i+1}", f"({titles.get(c['doc_id'], c['doc_id'])} p.{c['page']}) {c['text'][:1500]}") for i, c in enumerate(chunks)]
    j = _judge(question, evidence)
    if j:
        used = [int(e[1:]) - 1 for e in j.used_evidence if e[1:].isdigit() and int(e[1:]) <= len(chunks)]
        cits = [Citation(doc_id=chunks[i]["doc_id"], doc_title=titles.get(chunks[i]["doc_id"], ""), page=chunks[i]["page"],
                         chunk_id=chunks[i]["chunk_id"], quote=_best_quote(chunks[i]["text"], terms)) for i in used]
        status = _status(j.status) if j.sufficient else "UNKNOWN"
        text = j.answer if j.sufficient else "등록된 문서에서 이 질문에 직접 답하는 근거를 찾지 못했습니다. " + j.answer
        return _finish(conn, Answer(question=question, answer=text, status=status, tier="T3-retrieval", citations=cits, trace=trace), log)
    # offline extractive
    cits = [Citation(doc_id=c["doc_id"], doc_title=titles.get(c["doc_id"], ""), page=c["page"], chunk_id=c["chunk_id"],
                     quote=_best_quote(c["text"], terms)) for c in chunks[:3]]
    body = "\n".join(f"- ({c.doc_title} p.{c.page}) …{c.quote}…" for c in cits)
    return _finish(conn, Answer(question=question, answer=f"[offline·관련 원문 발췌]\n{body}", status="PARTIAL",
                                tier="T3-retrieval", citations=cits, trace=trace), log)


def _status(s: str) -> str:
    s = (s or "OK").upper()
    return s if s in {"OK", "UNKNOWN", "CONFLICT", "PARTIAL"} else "OK"


def _cits_from_rows(conn, rows: list[dict], titles: dict) -> list[Citation]:
    cits: list[Citation] = []
    for r in rows[:10]:
        cid = r.get("claim_id")
        if not cid:
            continue
        for chunk_id, doc_id, quote in conn.execute(
            "SELECT chunk_id, doc_id, quote FROM claim_provenance WHERE claim_id=? LIMIT 2", (cid,)
        ):
            cits.append(Citation(doc_id=doc_id, doc_title=titles.get(doc_id, doc_id), page=_chunk_page(conn, chunk_id),
                                 chunk_id=chunk_id, quote=quote, claim_id=cid))
    return cits


def _finish(conn, a: Answer, log: bool) -> Answer:
    if log:
        conn.execute(
            "INSERT INTO qa_log(question, tier, sql, answer, citations_json, trace_json) VALUES (?,?,?,?,?,?)",
            (a.question, a.tier, a.sql, a.answer, json.dumps([c.model_dump() for c in a.citations], ensure_ascii=False),
             json.dumps(a.trace | {"status": a.status}, ensure_ascii=False, default=str)),
        )
        conn.commit()
    return a
