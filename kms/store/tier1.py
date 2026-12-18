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


# ───────── v2 additions (add-only) ─────────
import re as _re

_PARTICLE = _re.compile(r"(에서|으로|까지|부터|은|는|이|가|을|를|의|에|로|와|과|도|만|요)$")
_STOP = {"무엇", "어떻게", "얼마", "인가요", "인가", "있나요", "되나요", "알려줘", "알려주세요", "뭐야", "가능한가요", "어떤", "경우", "있는", "무엇인", "어떻게", "얼마인가", "대한", "관한", "하는", "해야"}


def question_terms(question: str) -> list[str]:
    out: list[str] = []
    for t in _re.findall(r"[0-9A-Za-z가-힣]+", question):
        t = _PARTICLE.sub("", t) if len(t) > 2 else t
        if len(t) >= 2 and t not in _STOP and t.lower() not in out:
            out.append(t.lower())
    return out


def facts_for_question(conn: sqlite3.Connection, question: str, limit: int = 10, max_entities: int = 4) -> list[dict]:
    """Property-aware ranking of claims for a question.

    score = entity match (incl. partOf-inherited) + question terms found in subject/property/value/scope/condition.
    Returns claim dicts (with sources, inherited_from, score) best-first; SUPERSEDED excluded.
    """
    terms = question_terms(question)
    ents = find_entities(conn, question)[:max_entities]
    ent_score = {e["entity_id"]: e["score"] for e in ents}
    inherit: dict[str, tuple[str, int]] = {}  # claim subject -> (matched entity, depth)
    for eid in ent_score:
        inherit.setdefault(eid, (eid, 0))
        for r in conn.execute("SELECT ancestor_id, depth FROM entity_closure WHERE descendant_id=? AND depth>0", (eid,)):
            if r["ancestor_id"] not in inherit:
                inherit[r["ancestor_id"]] = (eid, r["depth"])
    rows = conn.execute(
        """SELECT c.claim_id, c.subject_id, s.label AS subject_label, c.prop_id, p.label_ko AS property, c.object_id,
                  o.label AS object_label, c.value_text, c.value_num, c.unit, c.scope, c.condition_text, c.status,
                  c.independent_sources
           FROM claim c JOIN entity s ON s.entity_id=c.subject_id JOIN onto_property p ON p.prop_id=c.prop_id
           LEFT JOIN entity o ON o.entity_id=c.object_id WHERE c.status!='SUPERSEDED'""").fetchall()
    import math
    blobs = []
    for r in rows:
        head = f"{r['subject_label']} {r['property']} {r['prop_id']}".lower()
        body = f"{r['object_label'] or ''} {r['value_text'] or ''} {r['scope']} {r['condition_text'] or ''}".lower()
        blobs.append((head, body))
    n = max(len(rows), 1)
    idf = {t: math.log(1 + n / (1 + sum(1 for h, b in blobs if t in h or t in b))) for t in terms}
    scored = []
    for r, (head, body) in zip(rows, blobs):
        sc = 0.0
        if r["subject_id"] in inherit:
            who, depth = inherit[r["subject_id"]]
            sc += 3.0 * ent_score[who] - 0.5 * depth
        hit = 0
        for t in terms:
            if t in head:
                sc += 1.5 * idf[t]
                hit += 1
            elif t in body:
                sc += 1.0 * idf[t]
                hit += 1
        if r["subject_id"] not in inherit and hit < 1:
            continue
        if sc <= 0:
            continue
        sc += 0.1 * min(r["independent_sources"], 3)
        scored.append((sc, r))
    scored.sort(key=lambda x: (-x[0], x[1]["claim_id"]))
    out = []
    for sc, r in scored[:limit]:
        d = dict(r)
        d["score"] = round(sc, 3)
        who, depth = inherit.get(d["subject_id"], (None, 0))
        d["inherited_from"] = d["subject_id"] if depth > 0 else None
        d["sources"] = _sources(conn, d["claim_id"])
        out.append(d)
    return out
