"""v2 deterministic evidence collection (no LLM). Owner: Engineer_2.

collect_evidence(conn, question, budget_chars=8000) -> EvidencePack
Order: property-aware facts (<=10) -> both sides of conflicts for matched entities -> class-view rows (aux, no citation).
Dedup by claim_id. Every item carries eid ('E1'..), quote and doc/page so the router can cite and verify.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..store import tier1
from ..store.views import snake


_LIST_CUES = ("종류", "목록", "모두", "각각", "나열", "몇 개", "어떤 나라", "어떤 국가", "구간", "예시", "시간대")


@dataclass
class EvidenceItem:
    eid: str
    kind: str                      # fact | conflict | view_row
    text: str                      # one-line rendering shown to the LLM
    claim_id: str | None = None
    quote: str = ""
    doc_id: str = ""
    page: int = 0
    chunk_id: str = ""
    extra_sources: list[dict] = field(default_factory=list)  # other corroborating spans
    meta: dict = field(default_factory=dict)


@dataclass
class EvidencePack:
    question: str
    items: list[EvidenceItem]
    entities: list[dict]
    chars: int
    ms: float

    def to_prompt(self) -> str:
        out = []
        for it in self.items:
            cite = f" ({it.doc_id} p.{it.page})" if it.doc_id else ""
            q = f' 원문: "{it.quote}"' if it.quote else ""
            out.append(f"[{it.eid}] {it.text}{cite}{q}")
        return "\n".join(out)

    def get(self, eid: str) -> EvidenceItem | None:
        return next((i for i in self.items if i.eid == eid), None)


def _value(f: dict) -> str:
    v = f.get("object_label") or f.get("value_text") or (None if f.get("value_num") is None else f"{f['value_num']:g}")
    if v is None:
        v = ""
    if f.get("unit") and f.get("value_num") is not None and f["unit"] not in str(v):
        v = f"{v}{f['unit']}"
    return str(v)


def _line(f: dict, tag: str = "") -> str:
    s = f"{f['subject_label']} | {f['property']} | {_value(f)}"
    if f.get("scope"):
        s += f" [조건:{f['scope']}]"
    if f.get("condition_text"):
        s += f" ※{f['condition_text']}"
    if f.get("inherited_from"):
        s += " (상위 엔티티에서 상속)"
    if f.get("status") == "CONFLICT":
        s += " ⚠출처 간 상충"
    return s + tag


def _item(eid: str, kind: str, f: dict, tag: str = "") -> EvidenceItem:
    srcs = f.get("sources") or []
    prim = next((s for s in srcs if s["role"] == "PRIMARY"), srcs[0] if srcs else None)
    it = EvidenceItem(eid=eid, kind=kind, text=_line(f, tag), claim_id=f["claim_id"],
                      meta={"score": f.get("score"), "status": f.get("status")})
    if prim:
        it.quote, it.doc_id, it.page, it.chunk_id = prim["quote"], prim["doc_id"], prim["page"], prim["chunk_id"]
        it.extra_sources = [s for s in srcs if s is not prim][:3]
    return it


def _conflict_claims(conn, entity_ids: list[str]) -> list[dict]:
    out = []
    if not entity_ids:
        return out
    ph = ",".join("?" * len(entity_ids))
    rows = conn.execute(
        f"""SELECT c.claim_id, c.subject_id, s.label AS subject_label, c.prop_id, p.label_ko AS property, o.label AS object_label,
                   c.value_text, c.value_num, c.unit, c.scope, c.condition_text, c.status
            FROM claim c JOIN entity s ON s.entity_id=c.subject_id JOIN onto_property p ON p.prop_id=c.prop_id
            LEFT JOIN entity o ON o.entity_id=c.object_id
            WHERE c.status='CONFLICT' AND c.subject_id IN ({ph}) ORDER BY c.subject_id, c.prop_id, c.scope, c.claim_id""",
        entity_ids).fetchall()
    for r in rows:
        d = dict(r)
        d["sources"] = tier1._sources(conn, d["claim_id"])
        out.append(d)
    return out


def _view_row(conn, entity: dict, max_chars: int = 600) -> str | None:
    view = f"v_{snake(entity['class_id'])}"
    try:
        r = conn.execute(f'SELECT * FROM "{view}" WHERE entity_id=?', (entity["entity_id"],)).fetchone()
    except Exception:
        return None
    if r is None:
        return None
    parts = [f"{k}={r[k]}" for k in r.keys() if k not in ("entity_id", "class_id") and r[k] not in (None, "")]
    s = f"[{view}] " + "; ".join(parts)
    return s[:max_chars]


def collect_evidence(conn, question: str, budget_chars: int = 8000, n_facts: int = 10, n_views: int = 2) -> EvidencePack:
    t0 = time.perf_counter()
    ents = tier1.find_entities(conn, question)[:4]
    if any(w in question for w in _LIST_CUES):
        n_facts = max(n_facts, 20)  # enumerations need more rows; the char budget still caps the pack
    facts = tier1.facts_for_question(conn, question, limit=n_facts)
    items: list[EvidenceItem] = []
    seen: set[str] = set()
    used = 0

    def add(it: EvidenceItem) -> bool:
        nonlocal used
        size = len(it.text) + len(it.quote) + 20
        if used + size > budget_chars:
            return False
        items.append(it)
        used += size
        return True

    for f in facts:
        if f["claim_id"] in seen:
            continue
        seen.add(f["claim_id"])
        if not add(_item(f"E{len(items)+1}", "fact", f)):
            break
    # conflicts: both sides, only for matched entities and only if a related fact is already in / entity matched
    for f in _conflict_claims(conn, [e["entity_id"] for e in ents if e["score"] >= 0.5]):
        if f["claim_id"] in seen:
            continue
        # keep only conflict groups touching the question (property/scope/value term overlap) to avoid noise
        terms = tier1.question_terms(question)
        blob = f"{f['property']} {f['prop_id']} {f['scope']} {f['value_text'] or ''} {f['object_label'] or ''}".lower()
        if terms and not any(t in blob for t in terms):
            continue
        seen.add(f["claim_id"])
        if not add(_item(f"E{len(items)+1}", "conflict", f)):
            break
    for e in ents[:n_views]:
        s = _view_row(conn, e)
        if s:
            add(EvidenceItem(eid=f"E{len(items)+1}", kind="view_row", text=s, meta={"entity_id": e["entity_id"]}))
    return EvidencePack(question=question, items=items, entities=ents, chars=used,
                        ms=round((time.perf_counter() - t0) * 1000, 1))
