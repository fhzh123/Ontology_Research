"""Aggregate judged answers, runs, and attributions into results.json. Owner: Engineer_5.

Scores are uncorrected. PPI and human calibration are out of scope, and every
result file says so with `calibration: "미보정"`.

Accuracy uses the judge `pass` bit. `pass=None` is ungraded (judge LLM
unavailable or an empty reason): those items stay out of the accuracy
denominator and are counted as `n_ungraded`. Latency, fallback, and the
"correct within 3 seconds and not a fallback" rate come from the run records.
A fallback is a timeout or any `llm_error` in the raw trace. The two regimes
are never averaged together. Latency and fallback still include ungraded
items, because those rates do not use the judge bit.

Intervals: Wilson 95% on the question count, and a document-cluster bootstrap.
A question's cluster is the first evidence span's doc_id, or the document
prefix of the first negative-certificate chunk when the question has no span.
"""
from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Optional

SLA_MS = 3000.0
Z95 = 1.959963984540054


def aggregate(
    dataset_path: Path,
    judged_dir: Path,
    runs_dir: Path,
    attribution_path: Path,
    out_path: Path,
    *,
    n_boot: int = 1000,
    seed: int = 0,
) -> Path:
    dataset = _read_jsonl(dataset_path)
    by_qid = {row["qid"]: row for row in dataset}
    judged = _load_groups(judged_dir)
    runs = _load_groups(runs_dir)
    causes = _read_jsonl(attribution_path) if Path(attribution_path).is_file() else []

    keys = sorted(set(judged) | set(runs))
    systems: dict[str, dict] = {}
    for system, regime in keys:
        systems.setdefault(system, {})[regime] = _one(
            by_qid,
            judged.get((system, regime), []),
            runs.get((system, regime), []),
            [c for c in causes if c.get("system") == system and c.get("regime") == regime],
            n_boot=n_boot,
            seed=seed,
        )

    payload = {
        "calibration": "미보정",
        "n_boot": n_boot,
        "seed": seed,
        "cluster_rule": "first span doc_id, else neg_certificate chunk doc prefix",
        "systems": systems,
        "delta": _delta(systems),
        "transitions": _transitions(judged),
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def wilson(successes: int, n: int, z: float = Z95) -> Optional[list[float]]:
    if n <= 0:
        return None
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 6), round(min(1.0, centre + half), 6)]


def cluster_bootstrap(rows: list[tuple[str, bool]], *, n_boot: int, seed: int) -> Optional[list[float]]:
    if not rows or n_boot <= 0:
        return None
    grouped: dict[str, list[bool]] = defaultdict(list)
    for cluster, ok in rows:
        grouped[cluster].append(ok)
    keys = sorted(grouped)
    rng = random.Random(seed)
    stats = []
    for _ in range(n_boot):
        drawn = [rng.choice(keys) for _ in keys]
        vals = [ok for key in drawn for ok in grouped[key]]
        stats.append(sum(vals) / len(vals))
    stats.sort()
    lo = stats[int(0.025 * (n_boot - 1))]
    hi = stats[int(0.975 * (n_boot - 1))]
    return [round(lo, 6), round(hi, 6)]


def percentile(values: list[float], p: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    idx = (len(ordered) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return round(ordered[lo] * (1 - frac) + ordered[hi] * frac, 3)


def _one(by_qid, judged_rows, run_rows, cause_rows, *, n_boot: int, seed: int) -> dict:
    judged = {row["qid"]: row for row in judged_rows}
    runs = {row["qid"]: row for row in run_rows}
    present = [qid for qid in by_qid if qid in judged]
    ungraded = [qid for qid in present if not _scored(judged[qid])]
    qids = [qid for qid in present if _scored(judged[qid])]
    passed = [qid for qid in qids if judged[qid].get("pass") is True]
    n = len(qids)
    accuracy = (len(passed) / n) if n else None
    clusters = [(_cluster(by_qid[qid]), judged[qid].get("pass") is True) for qid in qids]
    timed = [qid for qid in present if qid in runs]
    latencies = [runs[qid]["latency_ms"] for qid in timed if runs[qid].get("latency_ms") is not None]
    within = sum(1 for qid in timed if _within(runs[qid]))
    fallbacks = sum(1 for qid in timed if _fallback(runs[qid]))
    ready = 0
    for qid in qids:
        run = runs.get(qid)
        if run and judged[qid].get("pass") is True and _within(run) and not _fallback(run):
            ready += 1
    sla_n = len(timed)
    return {
        "n": n,
        "n_ungraded": len(ungraded),
        "n_missing_judgement": sum(1 for qid in by_qid if qid not in judged),
        "passed": len(passed),
        "accuracy": accuracy,
        "wilson": wilson(len(passed), n),
        "cluster_bootstrap": cluster_bootstrap(clusters, n_boot=n_boot, seed=seed),
        "by_archetype": _group(qids, judged, by_qid, "archetype"),
        "by_tier": _group(qids, judged, by_qid, "tier"),
        "by_doc": _group_doc(qids, judged, by_qid),
        "latency": {
            "n": len(latencies),
            "p50_ms": percentile(latencies, 0.5),
            "p95_ms": percentile(latencies, 0.95),
            "within_3s": within,
            "within_3s_rate": (within / sla_n) if sla_n else None,
            "sla_ms": SLA_MS,
        },
        "fallback_rate": (fallbacks / sla_n) if sla_n else None,
        "correct_within_3s_no_fallback": (ready / n) if n else None,
        "attribution": _cause_counts(cause_rows),
    }


def _group(qids, judged, by_qid, key: str) -> dict:
    buckets: dict[str, list[str]] = defaultdict(list)
    for qid in qids:
        buckets[str(by_qid[qid].get(key))].append(qid)
    return {name: _rate(ids, judged) for name, ids in sorted(buckets.items())}


def _group_doc(qids, judged, by_qid) -> dict:
    buckets: dict[str, list[str]] = defaultdict(list)
    for qid in qids:
        buckets[_cluster(by_qid[qid])].append(qid)
    return {name: _rate(ids, judged) for name, ids in sorted(buckets.items())}


def _scored(row: dict) -> bool:
    return row.get("pass") is True or row.get("pass") is False


def _rate(qids: list[str], judged: dict) -> dict:
    n = len(qids)
    passed = sum(1 for qid in qids if judged[qid].get("pass") is True)
    return {"n": n, "passed": passed, "accuracy": (passed / n) if n else None, "wilson": wilson(passed, n)}


def _cluster(item: dict) -> str:
    spans = item.get("spans") or []
    if spans and spans[0].get("doc_id"):
        return str(spans[0]["doc_id"])
    cert = item.get("neg_certificate") or []
    if cert and cert[0].get("chunk_id"):
        return str(cert[0]["chunk_id"]).split(":")[0]
    return "unknown"


def _within(run: dict) -> bool:
    latency = run.get("latency_ms")
    return latency is not None and latency <= SLA_MS and not run.get("error")


def _fallback(run: dict) -> bool:
    if run.get("timeout"):
        return True
    raw = ((run.get("trace") or {}).get("raw") or {})
    return bool(raw.get("llm_error"))


def _cause_counts(rows: list[dict]) -> dict:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[str(row.get("cause"))] += 1
    return dict(sorted(counts.items()))


def _delta(systems: dict) -> dict:
    out = {}
    regimes = sorted({regime for body in systems.values() for regime in body})
    for regime in regimes:
        rag = _accuracy(systems, "rag", regime)
        block = {}
        for name in ("v2", "v1"):
            acc = _accuracy(systems, name, regime)
            block[f"{name}_minus_rag"] = None if acc is None or rag is None else round(acc - rag, 6)
        out[regime] = block
    return out


def _accuracy(systems: dict, name: str, regime: str) -> Optional[float]:
    body = (systems.get(name) or {}).get(regime) or {}
    return body.get("accuracy")


def _transitions(judged: dict) -> dict:
    out = {}
    regimes = sorted({regime for _system, regime in judged})
    pairs = (("v2", "rag"), ("v1", "rag"), ("v2", "v1"))
    for regime in regimes:
        block = {}
        for left, right in pairs:
            a = {row["qid"]: row.get("pass") is True for row in judged.get((left, regime), []) if _scored(row)}
            b = {row["qid"]: row.get("pass") is True for row in judged.get((right, regime), []) if _scored(row)}
            shared = sorted(set(a) & set(b))
            # 0_to_1: `right` failed and `left` passed. Named left_vs_right.
            block[f"{left}_vs_{right}"] = {
                "0_to_1": [qid for qid in shared if (not b[qid]) and a[qid]],
                "1_to_0": [qid for qid in shared if b[qid] and (not a[qid])],
            }
        out[regime] = block
    return out


def _load_groups(directory: Path) -> dict[tuple[str, str], list[dict]]:
    directory = Path(directory)
    found: dict[tuple[str, str], list[dict]] = {}
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("*.jsonl")):
        rows = _read_jsonl(path)
        if not rows:
            continue
        system = rows[0].get("system")
        regime = rows[0].get("regime")
        if system and regime:
            found[(system, regime)] = rows
    return found


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows
