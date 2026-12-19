"""Ontology-blind corpus for dataset generation (report Finding 4).

`build_raw_corpus(src_db, dst)` copies ONLY `document` and `chunk` (post-OCR) into a new
SQLite file. `open_corpus(path)` opens it read-only with an authorizer that denies every
table except document/chunk (and an optional FTS index the generator may build in memory).
generate.py / qc.py must open the corpus only through `open_corpus` and must not import
kms.v1, kms.v2, kms.store or kms.ontology (enforced by tests/eval_v2/test_firewall.py).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

ALLOWED_TABLES = {"document", "chunk", "sqlite_master", "sqlite_schema", "sqlite_temp_master"}
DENIED_TABLES = {"onto_class", "onto_property", "entity", "entity_alias", "unresolved_alias", "entity_closure",
                 "claim", "claim_provenance", "conflict_queue", "rejected_claim", "coverage_statement",
                 "conflict_group", "entity_card", "qa_log", "pipeline_run"}


def build_raw_corpus(src_db: Path, dst: Path) -> dict:
    """Copy document+chunk from a built KMS db. Returns a manifest with a content hash."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    src = sqlite3.connect(f"file:{Path(src_db).resolve()}?mode=ro", uri=True)
    out = sqlite3.connect(dst)
    for t in ("document", "chunk"):
        ddl = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
        out.execute(ddl)
        cols = [r[1] for r in src.execute(f"PRAGMA table_info({t})")]
        rows = src.execute(f"SELECT {','.join(cols)} FROM {t} ORDER BY 1").fetchall()
        out.executemany(f"INSERT INTO {t}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)
    out.commit()
    h = hashlib.sha256()
    for r in out.execute("SELECT chunk_id, doc_id, page, text FROM chunk ORDER BY chunk_id"):
        h.update("\x1f".join(map(str, r)).encode())
        h.update(b"\x1e")
    man = {"source_db": str(src_db), "chunks": out.execute("SELECT count(*) FROM chunk").fetchone()[0],
           "documents": out.execute("SELECT count(*) FROM document").fetchone()[0], "corpus_sha256": h.hexdigest()}
    out.close(); src.close()
    Path(str(dst) + ".manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1))
    return man


def _authorizer(action, arg1, arg2, dbname, source):
    # arg1 is the table name for READ / SELECT-on-table actions
    if action == sqlite3.SQLITE_READ and arg1 and arg1 not in ALLOWED_TABLES and not arg1.startswith("fts_"):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def open_corpus(path: Path) -> sqlite3.Connection:
    """Read-only, firewalled connection. Reading any ontology table raises sqlite3.DatabaseError."""
    conn = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.set_authorizer(_authorizer)
    return conn


def corpus_hash(path: Path) -> str:
    return json.loads(Path(str(path) + ".manifest.json").read_text())["corpus_sha256"]
