"""Export a read-only KMS snapshot as a self-contained HTML explorer."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

_ASSETS = Path(__file__).parent
_PREVIEW_LIMIT = 1_000
_VERSIONS = {"v1", "v2"}
_ENTIRE_TABLES = {
    "document", "chunk", "onto_class", "onto_property", "entity", "entity_alias",
    "claim", "claim_provenance", "conflict_queue", "rejected_claim",
    "unresolved_alias", "coverage_statement", "pipeline_run", "qa_log",
}


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _json_default(value: object) -> str:
    if isinstance(value, bytes):
        return "0x" + value.hex()
    raise TypeError(f"Cannot embed {type(value).__name__} in HTML")


def _snapshot(db_path: Path) -> dict:
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        tables = {}
        for entry in conn.execute(
            """SELECT name, type FROM pragma_table_list
               WHERE schema = 'main' AND type <> 'shadow'
                 AND name NOT GLOB 'sqlite_*'
               ORDER BY type = 'view', name"""
        ):
            name, kind = entry
            quoted = _identifier(name)
            columns = [
                dict(column) for column in conn.execute(
                    "SELECT name, type, pk FROM pragma_table_info(?)", (name,)
                )
            ]
            foreign_keys = [
                dict(key) for key in conn.execute("SELECT * FROM pragma_foreign_key_list(?)", (name,))
            ]
            query = f"SELECT * FROM {quoted}"
            if primary_key := sorted((col for col in columns if col["pk"]), key=lambda col: col["pk"]):
                query += " ORDER BY " + ", ".join(_identifier(col["name"]) for col in primary_key)
            if name not in _ENTIRE_TABLES:
                query += f" LIMIT {_PREVIEW_LIMIT}"
            rows = [dict(row) for row in conn.execute(query)]
            count = len(rows)
            if name not in _ENTIRE_TABLES and count == _PREVIEW_LIMIT:
                count = conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            tables[name] = {
                "type": kind, "columns": columns, "foreignKeys": foreign_keys,
                "rows": rows, "count": count,
            }
        return {"tables": tables}


def build_viz(
    db_path: Path, out_dir: Path, quality: dict | None = None, eval: dict | None = None,
    *, version: str | None = None,
) -> list[Path]:
    """Generate index.html from a read-only snapshot.

    The standard v2 DB lives in out/v2. Pass version explicitly for a custom
    v2 build directory.
    """
    db_path = Path(db_path)
    if version is None:
        version = "v2" if db_path.parent.name == "v2" else "v1"
    if version not in _VERSIONS:
        raise ValueError(f"Unsupported visualization version: {version!r}")
    snapshot = _snapshot(db_path)
    snapshot.update(quality=quality, evaluation=eval)
    payload = json.dumps(snapshot, ensure_ascii=False, default=_json_default, separators=(",", ":"))
    # HTML parses script closing tags even in application/json script blocks.
    payload = payload.replace("<", r"\u003c")
    assets = {
        "STYLE": (_ASSETS / "style.css").read_text(encoding="utf-8"),
        "DATA": payload,
        "SCRIPT": "\n".join(
            (_ASSETS / name).read_text(encoding="utf-8")
            for name in ("app.js", "graph.js", "records.js")
        ),
    }
    template = (_ASSETS / "index.html").read_text(encoding="utf-8")
    template = template.replace("<!-- VERSION -->", version)
    for slot in ("STYLE", "SCRIPT"):
        template = template.replace(f"<!-- {slot} -->", assets[slot], 1)
    template = template.replace("<!-- DATA -->", assets["DATA"], 1)

    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / "index.html"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as temporary:
        path = Path(temporary.name)
        try:
            temporary.write(template)
            temporary.flush()
            path.replace(output)
        finally:
            path.unlink(missing_ok=True)
    return [output]
