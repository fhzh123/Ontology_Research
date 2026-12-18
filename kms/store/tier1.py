"""Tier-1 lookups: entity matching, facts with provenance, schema description for LLM prompts."""
from __future__ import annotations

import sqlite3

from kms.store.gatekeeper import norm_alias


def find_entities(conn: sqlite3.Connection, text: str, limit: int = 10) -> list[dict]:
    """Match entities by alias/label (exact > text-contains-alias > alias-contains-text) then FTS fallback."""
    q = norm_alias(text)
    if not q:
        return []
    best: dict[str, dict] = {}

    def add(eid, label, cls, score, how):
        if eid not in best or best[eid]["score"] < score:
            best[eid] = {"entity_id": eid, "label": label, "class_id": cls, "score": round(score, 3), "match": how}

    rows = conn.execute(
        "SELECT a.alias, e.entity_id, e.label, e.class_id FROM entity_alias a JOIN entity e ON e.entity_id=a.entity_id"
    ).fetchall()
    for r in rows:
        al = r["alias"]
        if al == q:
            add(r["entity_id"], r["label"], r["class_id"], 1.0, "alias_exact")
        elif len(al) >= 2 and al in q:
            add(r["entity_id"], r["label"], r["class_id"], 0.5 + 0.4 * len(al) / len(q), "alias_in_text")
        elif len(q) >= 2 and q in al:
            add(r["entity_id"], r["label"], r["class_id"], 0.4 + 0.3 * len(q) / len(al), "text_in_alias")
    for r in conn.execute("SELECT entity_id,label,class_id FROM entity"):
        lab = norm_alias(r["label"])
        if lab == q:
            add(r["entity_id"], r["label"], r["class_id"], 1.0, "label_exact")
        elif len(lab) >= 2 and lab in q:
            add(r["entity_id"], r["label"], r["class_id"], 0.5 + 0.4 * len(lab) / len(q), "label_in_text")
    if not best and len(q) >= 3:
        try:
            for r in conn.execute(
                """SELECT DISTINCT e.entity_id,e.label,e.class_id FROM chunk_fts f
                   JOIN claim_provenance cp ON cp.chunk_id=f.chunk_id
                   JOIN claim c ON c.claim_id=cp.claim_id
                   JOIN entity e ON e.entity_id=c.subject_id
                   WHERE chunk_fts MATCH ? LIMIT ?""", ('"' + q.replace('"', '""') + '"', limit)):
                add(r["entity_id"], r["label"], r["class_id"], 0.3, "fts")
        except sqlite3.OperationalError:
            pass
    return sorted(best.values(), key=lambda d: (-d["score"], d["entity_id"]))[:limit]


def _sources(conn, claim_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT cp.doc_id, d.title AS doc_title, ch.page, cp.chunk_id, cp.quote, cp.role, cp.span_start, cp.span_end
           FROM claim_provenance cp JOIN document d ON d.doc_id=cp.doc_id JOIN chunk ch ON ch.chunk_id=cp.chunk_id
           WHERE cp.claim_id=? ORDER BY cp.role, cp.doc_id, ch.page""", (claim_id,))]


def facts(conn: sqlite3.Connection, entity_id: str, prop_id: str | None = None,
          include_superseded: bool = False) -> list[dict]:
    """Claims of the entity and of its ancestors (partOf closure); inherited ones carry inherited_from."""
    anc = {entity_id: 0}
    for r in conn.execute("SELECT ancestor_id, depth FROM entity_closure WHERE descendant_id=? AND depth>0", (entity_id,)):
        anc[r["ancestor_id"]] = r["depth"]
    sql = """SELECT c.*, p.label_ko AS property, o.label AS object_label, s.label AS subject_label
             FROM claim c
             JOIN onto_property p ON p.prop_id=c.prop_id
             JOIN entity s ON s.entity_id=c.subject_id
             LEFT JOIN entity o ON o.entity_id=c.object_id
             WHERE c.subject_id=?"""
    rows = []
    for a_id, depth in sorted(anc.items(), key=lambda kv: kv[1]):
        q, args = sql, [a_id]
        if prop_id:
            q += " AND c.prop_id=?"
            args.append(prop_id)
        if not include_superseded:
            q += " AND c.status!='SUPERSEDED'"
        q += " ORDER BY c.prop_id, c.scope, c.claim_id"
        for r in conn.execute(q, args):
            d = dict(r)
            d["ancestor_id"], d["depth"] = a_id, depth
            rows.append(d)
    out = []
    for d in rows:
        d["inherited_from"] = d["ancestor_id"] if d["depth"] > 0 else None
        d["sources"] = _sources(conn, d["claim_id"])
        out.append(d)
    return out


_NOTES = """-- 규칙: 기본적으로 status='ACTIVE' 만 사용. status='CONFLICT'는 출처 간 상충(둘 다 보여줄 것).
-- scope='' 는 일반 규칙, scope!='' 는 해당 조건(예: 정규장)에만 적용. condition_text가 있으면 원문 단서를 함께 답할 것.
-- 출처는 v_provenance(claim_id)로 조회. 목록 부재(없음) 판단은 coverage 승인 없이는 UNKNOWN."""


def describe_schema(conn: sqlite3.Connection) -> str:
    """Text description of semantic views (columns + 3 example values) for LLM prompts."""
    lines = []
    views = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'v\\_%' ESCAPE '\\' ORDER BY name")]
    for v in views:
        n = conn.execute(f"SELECT COUNT(*) FROM {v}").fetchone()[0]
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({v})")]
        lines.append(f"VIEW {v}  ({n} rows)")
        for col in cols:
            ex = [r[0] for r in conn.execute(
                f'SELECT DISTINCT "{col}" FROM {v} WHERE "{col}" IS NOT NULL AND length(CAST("{col}" AS TEXT))<60 LIMIT 3')]
            lines.append(f"  - {col}: " + (", ".join(repr(x) for x in ex) if ex else "(no data)"))
    return _NOTES + "\n" + "\n".join(lines)
