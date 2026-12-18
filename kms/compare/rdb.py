"""RDB comparison -> out/compare/rdb.json (Owner: Engineer_2).

build(out_dir) reads each system's kms.db read-only. Default layout: out_dir = <out>/compare,
databases at <out>/v1_full/kms.db and <out>/v2_full/kms.db (falls back to <out>/v2/kms.db).
Pass `systems={"name": Path(db)}` to override (tests, extra systems such as an in-house one).
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ..store.gatekeeper import norm_alias

ROUTES = ["NEW", "IDEMPOTENT_REPLAY", "CORROBORATION", "SPECIFICITY_OVERRIDE", "SUPERSEDE", "CONFLICT"]
SCHEMA_VERSION = 1


def _open(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def _q(c, sql, args=()):
    return c.execute(sql, args).fetchall()


def _one(c, sql, args=()):
    return c.execute(sql, args).fetchone()[0]


def _has(c, name: str) -> bool:
    return _one(c, "SELECT COUNT(*) FROM sqlite_master WHERE name=?", (name,)) > 0


def _tables(c) -> list[dict]:
    out = []
    for r in _q(c, "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%' ORDER BY name"):
        n = r["name"]
        if "_fts" in n and n != "chunk_fts":
            continue  # fts shadow tables
        try:
            out.append({"name": n, "rows": _one(c, f'SELECT COUNT(*) FROM "{n}"')})
        except sqlite3.Error:
            pass
    return out


def _gate_decisions(c) -> dict:
    d: dict = {"source": "pipeline_run"}
    if not _has(c, "pipeline_run"):
        return d
    for r in _q(c, "SELECT stats_json FROM pipeline_run WHERE stage LIKE '%gatekeeper%' ORDER BY run_id DESC LIMIT 1"):
        try:
            d.update({k: v for k, v in json.loads(r[0]).items() if isinstance(v, (int, float))})
        except (TypeError, ValueError):
            pass
    return d


def _bucket(n: int) -> str:
    return "0" if n == 0 else "1" if n == 1 else "2-3" if n <= 3 else "4-9" if n <= 9 else "10+"


def _pct(sorted_vals: list[int], p: float) -> float:
    if not sorted_vals:
        return 0
    return sorted_vals[min(len(sorted_vals) - 1, int(p * len(sorted_vals)))]


def _entities(c) -> tuple[dict, dict]:
    counts = {r[0]: r[1] for r in _q(c, """SELECT e.entity_id, (SELECT COUNT(*) FROM claim x WHERE x.subject_id=e.entity_id OR x.object_id=e.entity_id)
                                            FROM entity e""")}
    vals = sorted(counts.values())
    total = len(vals)
    zero = sum(1 for v in vals if v == 0)
    hist: dict[str, int] = defaultdict(int)
    for v in vals:
        hist[_bucket(v)] += 1
    by_class = [dict(r) for r in _q(c, """
        SELECT e.class_id, COALESCE(k.label_ko, e.class_id) AS label_ko, COUNT(*) AS entities,
               (SELECT COUNT(*) FROM claim x JOIN entity s ON s.entity_id=x.subject_id WHERE s.class_id=e.class_id) AS claims
        FROM entity e LEFT JOIN onto_class k ON k.class_id=e.class_id GROUP BY e.class_id ORDER BY entities DESC LIMIT 25""")]
    ent = {
        "total": total, "zero_claim": zero, "zero_claim_rate": round(zero / total, 4) if total else 0.0,
        "claims_per_entity": {"min": vals[0] if vals else 0, "p50": statistics.median(vals) if vals else 0,
                              "mean": round(statistics.fmean(vals), 2) if vals else 0, "p90": _pct(vals, 0.9),
                              "max": vals[-1] if vals else 0},
        "histogram": [{"bucket": b, "n": hist.get(b, 0)} for b in ("0", "1", "2-3", "4-9", "10+")],
        "by_class": by_class,
    }
    return ent, counts


def _duplicates(c, counts: dict) -> dict:
    groups: dict[str, list] = defaultdict(list)
    for r in _q(c, "SELECT entity_id, label, class_id FROM entity"):
        groups[norm_alias(r["label"])].append(r)
    dups = []
    for key, rows in groups.items():
        if len({r["class_id"] for r in rows}) > 1:
            dups.append({"norm_label": key, "entities": [
                {"entity_id": r["entity_id"], "class_id": r["class_id"], "label": r["label"], "claims": counts.get(r["entity_id"], 0)}
                for r in sorted(rows, key=lambda r: r["entity_id"])]})
    dups.sort(key=lambda d: (-sum(e["claims"] for e in d["entities"]), d["norm_label"]))
    return {"count": len(dups), "examples": dups[:10]}


def _value(r) -> str:
    v = r["object_label"] or r["value_text"] or (None if r["value_num"] is None else f"{r['value_num']:g}")
    return "" if v is None else str(v) + (r["unit"] or "" if r["value_num"] is not None and r["unit"] and r["unit"] not in str(v) else "")


def _prov(c, claim_id: str) -> dict:
    r = _q(c, """SELECT cp.doc_id, ch.page, cp.quote FROM claim_provenance cp JOIN chunk ch ON ch.chunk_id=cp.chunk_id
                 WHERE cp.claim_id=? ORDER BY cp.role='PRIMARY' DESC, cp.doc_id LIMIT 1""", (claim_id,))
    return {"doc_id": r[0]["doc_id"], "page": r[0]["page"], "quote": r[0]["quote"]} if r else {"doc_id": "", "page": 0, "quote": ""}


def _conflicts(c) -> dict:
    total = _one(c, "SELECT COUNT(*) FROM conflict_queue")
    opened = _one(c, "SELECT COUNT(*) FROM conflict_queue WHERE status='OPEN'")
    in_status = _one(c, "SELECT COUNT(*) FROM claim WHERE status='CONFLICT'")
    ex = []
    for q in _q(c, "SELECT * FROM conflict_queue ORDER BY conflict_id LIMIT 10"):
        e = _one_row(c, """SELECT c.claim_id, s.label AS subject, p.label_ko AS property, c.scope, c.value_text, c.value_num, c.unit, o.label AS object_label
                           FROM claim c JOIN entity s ON s.entity_id=c.subject_id JOIN onto_property p ON p.prop_id=c.prop_id
                           LEFT JOIN entity o ON o.entity_id=c.object_id WHERE c.claim_id=?""", (q["existing_claim_id"],))
        try:
            inc = json.loads(q["incoming_json"])
        except ValueError:
            inc = {}
        ev = inc.get("evidence", {})
        ch = _one_row(c, "SELECT doc_id, page FROM chunk WHERE chunk_id=?", (ev.get("chunk_id"),))
        iv = (inc.get("object") or {}).get("label") or inc.get("value_text") or (None if inc.get("value_num") is None else f"{inc['value_num']:g}")
        item = {"conflict_id": q["conflict_id"], "subject": e["subject"] if e else "", "property": e["property"] if e else inc.get("prop_id", ""),
                "scope": e["scope"] if e else inc.get("scope", ""), "reason": q["reason"], "status": q["status"],
                "existing": {"claim_id": q["existing_claim_id"], "value": _value(e) if e else "", **(_prov(c, q["existing_claim_id"]))},
                "incoming": {"value": "" if iv is None else str(iv) + (inc.get("unit") or "" if inc.get("value_num") is not None and inc.get("unit") and inc["unit"] not in str(iv) else ""), "doc_id": ch["doc_id"] if ch else "", "page": ch["page"] if ch else 0,
                             "quote": ev.get("quote", "")}}
        ex.append(item)
    return {"queue_total": total, "open": opened, "claims_in_conflict_status": in_status, "examples": ex}


def _one_row(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return r


def _views(c) -> list[dict]:
    out = []
    for r in _q(c, "SELECT name FROM sqlite_master WHERE type='view' ORDER BY name"):
        n = r["name"]
        try:
            out.append({"name": n, "rows": _one(c, f'SELECT COUNT(*) FROM "{n}"'),
                        "columns": len(_q(c, f'PRAGMA table_info("{n}")'))})
        except sqlite3.Error as e:
            out.append({"name": n, "rows": None, "columns": None, "error": str(e)[:80]})
    return out


def summarize(db: Path) -> dict:
    c = _open(db)
    try:
        status = {r[0]: r[1] for r in _q(c, "SELECT status, COUNT(*) FROM claim GROUP BY status")}
        routes = {k: 0 for k in ROUTES} | {r[0]: r[1] for r in _q(c, "SELECT route, COUNT(*) FROM claim GROUP BY route")}
        rej = {r[0]: r[1] for r in _q(c, "SELECT reason, COUNT(*) FROM rejected_claim GROUP BY reason")}
        n_claim = _one(c, "SELECT COUNT(*) FROM claim")
        rej_total = sum(rej.values())
        prov_total = _one(c, "SELECT COUNT(*) FROM claim_provenance")
        prov_ok = _one(c, "SELECT COALESCE(SUM(verified),0) FROM claim_provenance")
        ents, counts = _entities(c)
        return {
            "db": str(db),
            "tables": _tables(c),
            "claim_status": {k: status.get(k, 0) for k in ("ACTIVE", "CONFLICT", "SUPERSEDED")} | {k: v for k, v in status.items() if k not in ("ACTIVE", "CONFLICT", "SUPERSEDED")},
            "routes": routes,
            "gate_decisions": _gate_decisions(c),
            "rejections": {"total": rej_total, "by_reason": rej,
                           "reject_rate": round(rej_total / (rej_total + n_claim), 4) if (rej_total + n_claim) else 0.0},
            "provenance": {"total": prov_total, "verified": prov_ok, "verified_rate": round(prov_ok / prov_total, 4) if prov_total else 0.0,
                           "by_role": {r[0]: r[1] for r in _q(c, "SELECT role, COUNT(*) FROM claim_provenance GROUP BY role")},
                           "claims_with_multi_source": _one(c, "SELECT COUNT(*) FROM (SELECT claim_id FROM claim_provenance GROUP BY claim_id HAVING COUNT(DISTINCT doc_id)>1)")},
            "claims_per_doc": [dict(r) for r in _q(c, """
                SELECT d.doc_id, d.title, d.doc_type,
                       (SELECT COUNT(DISTINCT cp.claim_id) FROM claim_provenance cp WHERE cp.doc_id=d.doc_id) AS claims,
                       (SELECT COUNT(*) FROM chunk ch WHERE ch.doc_id=d.doc_id) AS chunks
                FROM document d ORDER BY d.doc_id""")],
            "entities": ents,
            "duplicate_suspects": _duplicates(c, counts),
            "conflicts": _conflicts(c),
            "views": _views(c),
            "coverage": {"total": _one(c, "SELECT COUNT(*) FROM coverage_statement"),
                         "approved": _one(c, "SELECT COUNT(*) FROM coverage_statement WHERE approved_by IS NOT NULL")},
            "unresolved_aliases": _one(c, "SELECT COUNT(*) FROM unresolved_alias"),
        }
    finally:
        c.close()


def default_systems(out_dir: Path) -> dict[str, Path]:
    base = Path(out_dir).resolve().parent
    systems = {"v1": base / "v1_full" / "kms.db"}
    v2 = base / "v2_full" / "kms.db"
    systems["v2"] = v2 if v2.exists() else base / "v2" / "kms.db"
    return systems


def build(out_dir: Path, systems: dict[str, Path] | None = None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    systems = systems or default_systems(out_dir)
    data = {"schema_version": SCHEMA_VERSION, "generated_at": datetime.now().isoformat(timespec="seconds"), "systems": {}}
    for name, db in systems.items():
        data["systems"][name] = summarize(Path(db)) if Path(db).exists() else {"error": f"db not found: {db}"}
    p = out_dir / "rdb.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
