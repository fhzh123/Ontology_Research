"""DB open/init + TBox persistence."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from kms.models import TBox

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def connect(path: Path | str, reset: bool = False) -> sqlite3.Connection:
    """Open (and initialise) the KMS database.

    Autocommit mode (isolation_level=None): transactions are explicit
    (SAVEPOINT in gatekeeper, BEGIN/COMMIT by callers who want batching).
    """
    p = str(path)
    if p != ":memory:":
        pp = Path(p)
        pp.parent.mkdir(parents=True, exist_ok=True)
        if reset:
            for suffix in ("", "-wal", "-shm"):
                Path(p + suffix).unlink(missing_ok=True)
    conn = sqlite3.connect(p, isolation_level=None)
    conn.row_factory = sqlite3.Row
    if p != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("PRAGMA foreign_keys=ON")  # executescript may reset nothing, but be explicit
    return conn


def save_tbox(conn: sqlite3.Connection, tbox: TBox) -> None:
    """Upsert classes and properties (idempotent)."""
    conn.execute("SAVEPOINT save_tbox")
    try:
        conn.execute("PRAGMA defer_foreign_keys=ON")
        for c in tbox.classes:
            conn.execute(
                """INSERT INTO onto_class(class_id,label_ko,parent_id,definition,rigidity,origin)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(class_id) DO UPDATE SET label_ko=excluded.label_ko,
                     parent_id=excluded.parent_id, definition=excluded.definition,
                     rigidity=excluded.rigidity, origin=excluded.origin""",
                (c.class_id, c.label_ko, c.parent_id, c.definition, c.rigidity, c.origin),
            )
        for p in tbox.properties:
            conn.execute(
                """INSERT INTO onto_property(prop_id,label_ko,kind,domain,range,transitive,functional,definition,origin)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(prop_id) DO UPDATE SET label_ko=excluded.label_ko, kind=excluded.kind,
                     domain=excluded.domain, range=excluded.range, transitive=excluded.transitive,
                     functional=excluded.functional, definition=excluded.definition, origin=excluded.origin""",
                (p.prop_id, p.label_ko, p.kind, p.domain, p.range, int(p.transitive),
                 int(p.functional), p.definition, p.origin),
            )
        conn.execute("RELEASE save_tbox")
    except Exception:
        conn.execute("ROLLBACK TO save_tbox")
        conn.execute("RELEASE save_tbox")
        raise
