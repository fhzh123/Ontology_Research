"""Local test scaffolding (E4's db/gatekeeper are not importable from this branch)."""
import hashlib
import json
import sqlite3
from pathlib import Path

from kms.models import Chunk

ROOT = Path(__file__).resolve().parents[2]
FIX = Path(__file__).parent / "fixtures" / "chunks.json"


def load_chunks() -> list[Chunk]:
    return [Chunk(**c) for c in json.loads(FIX.read_text())]


def new_db(tbox, chunks) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "kms" / "schema.sql").read_text())
    for c in tbox.classes:
        conn.execute("INSERT OR IGNORE INTO onto_class VALUES (?,?,?,?,?,?)",
                     (c.class_id, c.label_ko, None, c.definition, c.rigidity, c.origin))
    for c in tbox.classes:
        conn.execute("UPDATE onto_class SET parent_id=? WHERE class_id=?", (c.parent_id, c.class_id))
    for p in tbox.properties:
        conn.execute("INSERT INTO onto_property VALUES (?,?,?,?,?,?,?,?,?)",
                     (p.prop_id, p.label_ko, p.kind, p.domain, p.range, int(p.transitive), int(p.functional), p.definition, p.origin))
    for d in sorted({c.doc_id for c in chunks}):
        conn.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,topic,sha256,page_count) VALUES (?,?,?,?,?,?,?,?)",
                     (d, f"title {d}", f"{d}.pdf", f"/x/{d}.pdf", "교육자료", None, hashlib.sha256(d.encode()).hexdigest(), 1))
    for c in chunks:
        conn.execute("INSERT INTO chunk VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (c.chunk_id, c.doc_id, c.page, c.seq, c.kind, json.dumps(c.section_path, ensure_ascii=False),
                      c.text, c.char_start, c.char_end, c.source))
    conn.commit()
    return conn


def naive_gate(conn, results, chunks):
    """Minimal stand-in for E4's gatekeeper: span check + insert (no routing)."""
    by_id = {c.chunk_id: c for c in chunks}
    n = 0
    for r in results:
        for cl in r.claims:
            ch = by_id[cl.evidence.chunk_id]
            i = ch.text.find(cl.evidence.quote)
            if i < 0 or cl.subject.entity_id is None:
                continue
            key = "|".join(map(str, (cl.subject.entity_id, cl.prop_id, cl.object.entity_id if cl.object else cl.value_text, cl.scope)))
            cid = "C" + hashlib.sha1(key.encode()).hexdigest()[:10]
            if conn.execute("SELECT 1 FROM claim WHERE claim_id=?", (cid,)).fetchone():
                continue
            conn.execute("INSERT INTO claim(claim_id,subject_id,prop_id,object_id,value_text,value_num,unit,scope,condition_text,"
                         "has_unmodeled_condition,route,confidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (cid, cl.subject.entity_id, cl.prop_id, cl.object.entity_id if cl.object else None, cl.value_text,
                          cl.value_num, cl.unit, cl.scope, cl.condition_text, int(bool(cl.condition_text)), "NEW", cl.confidence))
            conn.execute("INSERT INTO claim_provenance VALUES (?,?,?,?,?,?,?,?,?)",
                         (cid, ch.chunk_id, ch.doc_id, "PRIMARY", cl.evidence.quote, ch.char_start + i,
                          ch.char_start + i + len(cl.evidence.quote), 1, cl.extractor))
            n += 1
    conn.commit()
    return n
