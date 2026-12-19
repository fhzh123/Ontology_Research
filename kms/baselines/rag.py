"""Plain chunk RAG baseline (= Study 2 "M0 Retrieved").

No ontology, no facts, no cards, no views: only the `chunk` table. To isolate the ontology's
contribution, everything else is identical to the v2 system:
  * retriever  : kms.v2.retrieve.retrieve (same FTS weighting + same-page neighbours)
  * packing    : same char budget (KMS_V2_BUDGET_CHARS, default 8000), same E-id scheme
  * reader     : same model, same prompt (V2_SYS), fast mode (thinking off), same deadline
  * checking   : same citation verification -> PARTIAL on unverifiable citations
So  Acc(v2) - Acc(rag)  is the marginal ontology lift (report: ΔOnto = Retrieved M4 - M0).
"""
from __future__ import annotations

import sqlite3
import time

from kms.models import Answer
from kms.v2 import router as R
from kms.v2.retrieve import retrieve


def answer(conn: sqlite3.Connection, question: str, log: bool = False) -> Answer:
    t0 = time.perf_counter()
    trace: dict = {"version": "rag", "stages_ms": {}, "llm_calls": 0, "sources": {"chunks": "v2.retrieve", "facts": "none"}}
    t = time.perf_counter()
    titles = R._doc_titles(conn)
    items = []
    for c in retrieve(conn, question, k=R.MAX_CHUNKS):
        text = c.get("text") or ""
        items.append({"kind": "chunk", "text": text, "doc_id": c["doc_id"], "page": c.get("page", 0),
                      "chunk_id": c["chunk_id"], "quote": c.get("quote") or text[:200], "claim_id": None})
    ev = R._pack(items)
    trace["stages_ms"]["collect"] = round((time.perf_counter() - t) * 1000, 1)
    trace["evidence"] = {"items": len(ev), "chars": sum(len(e["line"]) for e in ev),
                         "chunk_ids": [e["chunk_id"] for e in ev]}
    if not ev:
        a = Answer(question=question, answer="문서에서 근거를 찾지 못했습니다.", status="UNKNOWN", tier="rag", trace=trace)
    else:
        t = time.perf_counter()
        out, err = R._call_llm(question, ev)
        trace["llm_calls"] = 1
        trace["stages_ms"]["llm"] = round((time.perf_counter() - t) * 1000, 1)
        if out is None:
            top = ev[0]
            msg = "응답 시간 초과로 근거만 제시합니다." if err == "timeout" else f"답변 생성 실패({err})."
            a = Answer(question=question, answer=f"{msg} {top['line'][:300]} [{top['eid']}]", status="PARTIAL", tier="rag",
                       citations=[R._cite(top, titles)], trace=trace | {"llm_error": err})
        else:
            ok, bad = R._verify(out, ev, conn)
            status = out.status if out.status in ("OK", "UNKNOWN", "CONFLICT", "PARTIAL") else "PARTIAL"
            if status in ("OK", "CONFLICT") and (bad or not ok):
                status = "PARTIAL"
            trace["citations"] = {"verified": [e["eid"] for e in ok], "dropped": bad}
            a = Answer(question=question, answer=out.answer, status=status, tier="rag",
                       citations=[R._cite(e, titles) for e in ok], trace=trace)
    a.trace["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return a
