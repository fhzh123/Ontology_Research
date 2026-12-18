"""Load source documents and their trigram index in a single transaction."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .pdf import identify, read_pdf


def _replace(conn, parsed):
    doc = parsed.document
    key = (doc.doc_id,)
    conn.execute("DELETE FROM chunk_fts WHERE chunk_id IN "
                 "(SELECT chunk_id FROM chunk WHERE doc_id=?)", key)
    # Foreign keys deliberately prevent orphaning verified evidence.
    conn.execute("DELETE FROM chunk WHERE doc_id=?", key)
    conn.execute("DELETE FROM document WHERE doc_id=?", key)
    conn.execute("""INSERT INTO document
        (doc_id,title,filename,path,doc_type,topic,sha256,page_count)
        VALUES (:doc_id,:title,:filename,:path,:doc_type,:topic,:sha256,:page_count)""",
        doc.model_dump())
    conn.executemany("""INSERT INTO chunk
        (chunk_id,doc_id,page,seq,kind,section_path,text,char_start,char_end,source)
        VALUES (:chunk_id,:doc_id,:page,:seq,:kind,:section_path,:text,:char_start,:char_end,:source)""",
        (c.model_dump() | {"section_path": json.dumps(c.section_path, ensure_ascii=False)}
         for c in parsed.chunks))
    conn.executemany("INSERT INTO chunk_fts(chunk_id,text) VALUES (?,?)",
                     ((c.chunk_id, c.text) for c in parsed.chunks))


def _load(conn, path, ocr):
    doc_id, _ = identify(path)
    digest = sha256(path.read_bytes()).hexdigest()
    if conn.execute("SELECT 1 FROM document WHERE doc_id=? AND sha256=?",
                    (doc_id, digest)).fetchone():
        for row in conn.execute("SELECT stats_json FROM pipeline_run WHERE stage='ingest' "
                                "AND status='ok' ORDER BY run_id DESC"):
            previous = json.loads(row[0]).get(doc_id)
            if previous and previous["sha256"] == digest:
                return previous | {"skipped": True}
    parsed = read_pdf(path, ocr=ocr)
    _replace(conn, parsed)
    return dict(pages=parsed.document.page_count, chunks=len(parsed.chunks),
                tables=parsed.table_count,
                ocr_pages=len({c.page for c in parsed.chunks if c.source == "ocr"}),
                needs_ocr_pages=len(parsed.needs_ocr), needs_ocr=parsed.needs_ocr,
                skipped=False, sha256=parsed.document.sha256)


def ingest_all(pdf_dir: Path, conn: sqlite3.Connection, ocr: bool = True) -> dict:
    stats = {}
    with conn:
        run = conn.execute("INSERT INTO pipeline_run(stage,started_at,status) "
                           "VALUES ('ingest',datetime('now'),'running')").lastrowid
        conn.execute("SAVEPOINT sources")
        try:
            for path in sorted(Path(pdf_dir).glob("*.pdf")):
                doc_id, _ = identify(path)
                if doc_id in stats:
                    raise ValueError(f"Duplicate document number: {doc_id}")
                stats[doc_id] = _load(conn, path, ocr)
        except Exception as exc:
            conn.execute("ROLLBACK TO sources")
            error = exc
        else:
            error = None
        conn.execute("RELEASE sources")
        conn.execute("UPDATE pipeline_run SET finished_at=datetime('now'),status=?,stats_json=? "
                     "WHERE run_id=?", ("failed" if error else "ok",
                     json.dumps({"error": str(error)} if error else stats), run))
    if error:
        raise error
    return stats
