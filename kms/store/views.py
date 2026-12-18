"""Semantic-contract views exposed to Text-to-SQL."""
from __future__ import annotations

import hashlib
import re
import sqlite3


def snake(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()
    s = re.sub(r"[^a-z0-9_]+", "_", s).strip("_")
    return s or "x" + hashlib.sha1(name.encode()).hexdigest()[:6]


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


V_FACT = """
CREATE VIEW v_fact AS
SELECT c.claim_id, c.subject_id, s.label AS subject_label, s.class_id AS subject_class,
       c.prop_id, p.label_ko AS property,
       c.object_id, o.label AS object_label,
       c.value_text, c.value_num, c.unit,
       COALESCE(o.label, c.value_text, CAST(c.value_num AS TEXT)) AS value,
       c.scope, c.condition_text, c.has_unmodeled_condition, c.valid_from, c.valid_to,
       c.status, c.route, c.confidence, c.independent_sources,
       (SELECT COUNT(*) FROM claim_provenance cp WHERE cp.claim_id=c.claim_id) AS sources,
       (SELECT group_concat(doc_id, ',') FROM (SELECT DISTINCT doc_id FROM claim_provenance cp WHERE cp.claim_id=c.claim_id ORDER BY doc_id)) AS doc_ids,
       (SELECT group_concat(pg, ',') FROM (SELECT DISTINCT cp.doc_id||':p'||ch.page AS pg FROM claim_provenance cp JOIN chunk ch ON ch.chunk_id=cp.chunk_id WHERE cp.claim_id=c.claim_id ORDER BY pg)) AS pages
FROM claim c
JOIN entity s ON s.entity_id=c.subject_id
JOIN onto_property p ON p.prop_id=c.prop_id
LEFT JOIN entity o ON o.entity_id=c.object_id
"""

V_CONFLICT = """
CREATE VIEW v_conflict AS
SELECT q.conflict_id, q.status AS queue_status, q.reason, q.existing_claim_id,
       s.label AS subject_label, p.label_ko AS property, c.scope,
       COALESCE(o.label, c.value_text, CAST(c.value_num AS TEXT)) AS existing_value,
       q.incoming_json, q.created_at
FROM conflict_queue q
LEFT JOIN claim c ON c.claim_id=q.existing_claim_id
LEFT JOIN entity s ON s.entity_id=c.subject_id
LEFT JOIN onto_property p ON p.prop_id=c.prop_id
LEFT JOIN entity o ON o.entity_id=c.object_id
"""

V_PROV = """
CREATE VIEW v_provenance AS
SELECT cp.claim_id, cp.role, cp.doc_id, d.title AS doc_title, d.doc_type, ch.page, cp.chunk_id,
       cp.quote, cp.span_start, cp.span_end, cp.verified, cp.extractor
FROM claim_provenance cp
JOIN document d ON d.doc_id=cp.doc_id
JOIN chunk ch ON ch.chunk_id=cp.chunk_id
"""


def _descendants(conn, class_id: str) -> list[str]:
    out, todo = [], [class_id]
    while todo:
        c = todo.pop()
        if c in out:
            continue
        out.append(c)
        todo += [r[0] for r in conn.execute("SELECT class_id FROM onto_class WHERE parent_id=?", (c,))]
    return out


def _ancestors(conn, class_id: str) -> list[str]:
    out, cur = [], class_id
    while cur and cur not in out:
        out.append(cur)
        r = conn.execute("SELECT parent_id FROM onto_class WHERE class_id=?", (cur,)).fetchone()
        cur = r[0] if r else None
    return out


def _class_view(conn, class_id: str) -> str:
    anc = _ancestors(conn, class_id)
    props = conn.execute(
        f"SELECT * FROM onto_property WHERE domain IN ({','.join('?'*len(anc))}) ORDER BY prop_id", anc
    ).fetchall()
    desc = _descendants(conn, class_id)
    cols, used = [], {"entity_id", "label", "class_id"}
    for p in props:
        col = snake(p["prop_id"])
        if col in used:
            col += "_val"
        used.add(col)
        if p["kind"] == "datatype":
            val = "COALESCE(c.value_text, CAST(c.value_num AS TEXT))"
            tbl = "claim c"
        else:
            val = "o.label"
            tbl = "claim c JOIN entity o ON o.entity_id=c.object_id"
        base = f"{tbl} WHERE c.subject_id=e.entity_id AND c.prop_id={_q(p['prop_id'])} AND c.status IN ('ACTIVE','CONFLICT')"
        cols.append(f"(SELECT group_concat(v, ' | ') FROM (SELECT DISTINCT {val} AS v FROM {base} ORDER BY v)) AS {col}")
        if p["kind"] == "datatype" and p["range"] in ("xsd:decimal", "xsd:integer"):
            cols.append(f"(SELECT MAX(c.value_num) FROM {base}) AS {col}_num")
    sel = ",\n       ".join(["e.entity_id", "e.label", "e.class_id"] + cols)
    return (f"CREATE VIEW v_{snake(class_id)} AS\nSELECT {sel}\nFROM entity e\n"
            f"WHERE e.class_id IN ({','.join(_q(c) for c in desc)})")


def build_semantic_views(conn: sqlite3.Connection) -> list[str]:
    """(Re)create v_fact, v_conflict, v_provenance and one v_<class> pivot per class. Returns view names."""
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'v\\_%' ESCAPE '\\'").fetchall():
        conn.execute(f"DROP VIEW IF EXISTS {name}")
    names = []
    for name, ddl in (("v_fact", V_FACT), ("v_conflict", V_CONFLICT), ("v_provenance", V_PROV)):
        conn.execute(ddl)
        names.append(name)
    for (cid,) in conn.execute("SELECT class_id FROM onto_class ORDER BY class_id").fetchall():
        vn = f"v_{snake(cid)}"
        if vn in names:
            continue
        conn.execute(_class_view(conn, cid))
        names.append(vn)
    return names
