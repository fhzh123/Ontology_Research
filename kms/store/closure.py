"""Transitive closure over partOf claims."""
from __future__ import annotations

import sqlite3


def rebuild_closure(conn: sqlite3.Connection) -> int:
    """Recompute entity_closure (depth 0 = self). Returns row count. Raises ValueError on partOf cycle."""
    parents: dict[str, set[str]] = {}
    for r in conn.execute(
        "SELECT subject_id, object_id FROM claim WHERE prop_id='partOf' AND object_id IS NOT NULL AND status IN ('ACTIVE','CONFLICT')"
    ):
        parents.setdefault(r[0], set()).add(r[1])

    # cycle detection (DFS colouring)
    WHITE, GREY, BLACK = 0, 1, 2
    color: dict[str, int] = {}

    def visit(n: str, path: list[str]):
        color[n] = GREY
        for p in parents.get(n, ()):
            if color.get(p, WHITE) == GREY:
                raise ValueError("partOf cycle: " + " -> ".join(path + [n, p]))
            if color.get(p, WHITE) == WHITE:
                visit(p, path + [n])
        color[n] = BLACK

    for n in list(parents):
        if color.get(n, WHITE) == WHITE:
            visit(n, [])

    rows: dict[tuple[str, str], int] = {}
    for (eid,) in conn.execute("SELECT entity_id FROM entity").fetchall():
        rows[(eid, eid)] = 0
        frontier, depth, seen = {eid}, 0, {eid}
        while frontier:
            depth += 1
            nxt = set()
            for n in frontier:
                for p in parents.get(n, ()):
                    if p not in seen:
                        seen.add(p)
                        nxt.add(p)
                        rows[(p, eid)] = depth
            frontier = nxt

    conn.execute("SAVEPOINT closure")
    try:
        conn.execute("DELETE FROM entity_closure")
        conn.executemany(
            "INSERT INTO entity_closure(ancestor_id,descendant_id,depth) VALUES(?,?,?)",
            [(a, d, dep) for (a, d), dep in rows.items()],
        )
        conn.execute("RELEASE closure")
    except Exception:
        conn.execute("ROLLBACK TO closure")
        conn.execute("RELEASE closure")
        raise
    return len(rows)
