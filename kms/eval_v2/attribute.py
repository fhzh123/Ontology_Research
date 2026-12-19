"""F0-F6 failure attribution waterfall (report Finding 6). Owner: Engineer_2.

The earliest broken layer is the cause:
  F0 SLA timeout (terminal)  ->  F2 never reached (gold chunk neither in evidence nor behind any claim; v1/v2)
  ->  F3 TBox gap/blob (value only inside a `description` claim)  ->  F4 ABox extraction/split (no claim carries the value)
  ->  F5 retrieval (claim/chunk exists but not in the evidence pack)  ->  F6 reasoner (evidence had it, answer still wrong,
  or conflict not surfaced / value asserted on an abstain question).
F1 (judge defect) is a flag, never a cause. rag has no TBox/ABox: only F0, F5, F6. Diagnostic rules on observable
artifacts, not proofs (a counterfactual gold-chunk injection would be needed to prove causes).
Databases are opened read-only; this module imports nothing from the systems under test.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .judge import match_nugget

STAGE_ORDER = ["F2", "F3", "F4", "F5", "F6"]


def _read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


class _Db:
    def __init__(self, path: Path):
        self.c = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
        self.c.row_factory = sqlite3.Row

    def claims_from_chunks(self, chunk_ids: set[str]) -> list[dict]:
        if not chunk_ids:
            return []
        ph = ",".join("?" * len(chunk_ids))
        rows = self.c.execute(
            f"""SELECT c.claim_id, c.prop_id, c.value_text, c.value_num, c.unit, c.scope, c.condition_text,
                       o.label AS object_label, cp.chunk_id
                FROM claim_provenance cp JOIN claim c ON c.claim_id=cp.claim_id
                LEFT JOIN entity o ON o.entity_id=c.object_id WHERE cp.chunk_id IN ({ph})""", list(chunk_ids)).fetchall()
        return [dict(r) for r in rows]

    def chunks_of_claims(self, claim_ids: list[str]) -> set[str]:
        if not claim_ids:
            return set()
        ph = ",".join("?" * len(claim_ids))
        return {r[0] for r in self.c.execute(f"SELECT chunk_id FROM claim_provenance WHERE claim_id IN ({ph})", claim_ids)}


def _value_text(c: dict) -> str:
    parts = [c.get("object_label") or "", c.get("value_text") or ""]
    if c.get("value_num") is not None:
        parts.append(f"{c['value_num']:g}{c.get('unit') or ''}")
    return " ".join(p for p in parts if p)


def _nugget_stage(n: dict, rec: dict, run: dict, db: _Db | None) -> tuple[str, str]:
    spans = {s["sid"]: s for s in rec.get("spans") or []}
    gold = {spans[s]["chunk_id"] for s in n.get("span_ids") or [] if s in spans} or {s["chunk_id"] for s in spans.values()}
    tr = run.get("trace") or {}
    ev_chunks = set(tr.get("evidence_chunk_ids") or [])
    ev_claims = list(tr.get("evidence_claim_ids") or [])
    if db is None:  # rag
        return ("F6", "gold chunk was in the evidence") if gold & ev_chunks else ("F5", "gold chunk not in retrieved evidence")
    ev_chunks |= db.chunks_of_claims(ev_claims)
    claims = db.claims_from_chunks(gold)
    if not (gold & ev_chunks) and not claims:
        return "F2", "gold chunk absent from evidence and no claim was extracted from it"
    typed = [c for c in claims if c["prop_id"] != "description" and match_nugget(n, _value_text(c)) == "support"]
    if not typed:
        blob = [c for c in claims if c["prop_id"] == "description" and
                (match_nugget(n, _value_text(c)) == "support" or match_nugget(n, c.get("condition_text") or "") == "support")]
        return ("F3", "value only inside a description claim") if blob else ("F4", "no claim from the gold chunk carries the value")
    if not ({c["claim_id"] for c in typed} & set(ev_claims)) and not (gold & ev_chunks):
        return "F5", "typed claim exists but is not in the evidence pack"
    return "F6", "evidence contained the value"


def attribute_record(rec: dict, run: dict, judged: dict, db: _Db | None) -> dict:
    base = {"qid": judged["qid"], "system": judged["system"], "regime": judged["regime"], "archetype": rec.get("archetype"),
            "expected_state": rec.get("expected_state"), "f1_flag": bool(judged.get("f1_flag")), "detail": {}}
    if run.get("timeout"):
        return base | {"cause": "F0", "detail": {"why": "SLA timeout; no answer generated"}}
    verdict = {n["nid"]: n["verdict"] for n in judged.get("nuggets") or []}
    vital = [n for n in rec.get("nuggets") or [] if n.get("vital", True)]
    failing = [n for n in vital if verdict.get(n["nid"]) != "support"]
    if not failing:
        why = "state/citation/abstention failure with all vital nuggets present"
        return base | {"cause": "F6", "detail": {"why": why, "notes": judged.get("notes", "")}}
    per = []
    for n in failing:
        st, why = _nugget_stage(n, rec, run, db)
        per.append({"nid": n["nid"], "stage": st, "why": why})
    cause = min((p["stage"] for p in per), key=STAGE_ORDER.index)
    return base | {"cause": cause, "detail": {"nuggets": per}}


def attribute(dataset, judged_dir, runs_dir, dbs: dict[str, Path], out_path=None) -> Path:
    """Write attribution.jsonl for every failed (pass == False) judged record; ungraded (pass None) are marked UNGRADED."""
    ds = {r["qid"]: r for r in _read_jsonl(dataset)}
    judged_dir, runs_dir = Path(judged_dir), Path(runs_dir)
    out = Path(out_path) if out_path else judged_dir.parent / "attribution.jsonl"
    opened: dict[str, _Db] = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for jf in sorted(judged_dir.glob("*.jsonl")):
            runs = {r["qid"]: r for r in _read_jsonl(runs_dir / jf.name)} if (runs_dir / jf.name).exists() else {}
            for j in _read_jsonl(jf):
                if j.get("pass") is True:
                    continue
                rec, run = ds.get(j["qid"]), runs.get(j["qid"], {})
                if rec is None:
                    continue
                if j.get("pass") is None:
                    row = {"qid": j["qid"], "system": j["system"], "regime": j["regime"], "archetype": rec.get("archetype"),
                           "expected_state": rec.get("expected_state"), "cause": "UNGRADED", "f1_flag": True, "detail": {"notes": j.get("notes", "")}}
                else:
                    sysname = j["system"]
                    if sysname in dbs and sysname not in opened:
                        opened[sysname] = _Db(dbs[sysname])
                    row = attribute_record(rec, run, j, opened.get(sysname))
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return out
