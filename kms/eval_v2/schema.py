"""Dataset item JSON Schema (draft 2020-12) and deterministic validator for Study 2 (EVAL2).

Owner: Engineer_8 (Carbon).
Validates records in `candidates.jsonl` (pre-QC) and `eval_dataset_v2.jsonl` (post-QC).
Must remain ontology-blind: does not import kms.v1, kms.v2, kms.store, kms.ontology, etc.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ARCHETYPES = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8")
EXPECTED_STATES = (
    "ANSWERABLE",
    "PARTIAL_CONSTRAINT_VIOLATION",
    "CONFLICTING_SOURCES",
    "LCWA_NEGATIVE",
    "UNKNOWN_ABSTAIN",
)
NUGGET_KINDS = ("value", "time", "date", "state", "count", "entity", "step", "text")
COMPARATORS = ("eq", "ge", "le", "range", None)
POLARITIES = ("pos", "neg")
NEG_LABELS = ("NEAR_MISS", "LEAK", "IRRELEVANT", None)

# JSON Schema Draft 2020-12 for a single question record in candidates.jsonl / eval_dataset_v2.jsonl.
ITEM_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://kms.local/schemas/eval_dataset_v2.schema.json",
    "title": "OntoBench-v2 Evaluation Item",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "qid",
        "archetype",
        "question",
        "scope",
        "expected_state",
        "reference_answer",
        "nuggets",
        "spans",
        "proof_groups",
        "neg_certificate",
        "gen",
        "tier",
        "sni",
        "qc",
    ],
    "properties": {
        "qid": {"type": "string", "minLength": 1},
        "archetype": {"type": "string", "enum": list(ARCHETYPES)},
        "question": {"type": "string", "minLength": 1},
        "scope": {
            "type": "object",
            "additionalProperties": False,
            "required": ["subject", "predicate", "as_of", "conditions"],
            "properties": {
                "subject": {"type": ["string", "null"]},
                "predicate": {"type": ["string", "null"]},
                "as_of": {"type": ["string", "null"]},
                "conditions": {"type": "array", "items": {"type": "string"}},
            },
        },
        "expected_state": {"type": "string", "enum": list(EXPECTED_STATES)},
        "reference_answer": {"type": "string"},
        "nuggets": {
            "type": "array",
            "items": {"$ref": "#/$defs/nugget"},
        },
        "spans": {
            "type": "array",
            "items": {"$ref": "#/$defs/span"},
        },
        "proof_groups": {
            "type": "array",
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "minLength": 1},
            },
        },
        "neg_certificate": {
            "type": ["array", "null"],
            "items": {"$ref": "#/$defs/neg_entry"},
        },
        "gen": {
            "type": "object",
            "required": ["model", "anchor_type", "anchor_chunk", "prompt_sha1"],
            "properties": {
                "model": {"type": "string", "minLength": 1},
                "anchor_type": {"type": "string", "minLength": 1},
                "anchor_chunk": {"type": ["string", "null"]},
                "prompt_sha1": {"type": "string", "minLength": 1},
            },
        },
        "tier": {"enum": [1, 2, 3, None]},
        "sni": {
            "oneOf": [
                {"type": "null"},
                {"type": "number", "minimum": 0.0, "maximum": 1.0},
            ],
        },
        "qc": {
            "type": "object",
            "required": ["g1", "g2", "g3", "g4", "g5"],
            "properties": {
                "g1": {"type": ["boolean", "string", "object", "null"]},
                "g2": {"type": ["boolean", "string", "object", "null"]},
                "g3": {"type": ["boolean", "string", "object", "null"]},
                "g4": {"type": ["boolean", "string", "object", "null"]},
                "g5": {"type": ["boolean", "string", "object", "null"]},
            },
        },
    },
    "$defs": {
        "nugget": {
            "type": "object",
            "additionalProperties": False,
            "required": ["nid", "kind", "value", "unit", "comparator", "polarity", "vital", "span_ids"],
            "properties": {
                "nid": {"type": "string", "minLength": 1},
                "kind": {"type": "string", "enum": list(NUGGET_KINDS)},
                "value": {"type": "string", "minLength": 1},
                "unit": {"type": ["string", "null"]},
                "comparator": {"enum": list(COMPARATORS)},
                "polarity": {"type": "string", "enum": list(POLARITIES)},
                "vital": {"type": "boolean"},
                "span_ids": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "string", "minLength": 1},
                },
            },
        },
        "span": {
            "type": "object",
            "additionalProperties": False,
            "required": ["sid", "chunk_id", "doc_id", "page", "start", "end", "text", "sha1"],
            "properties": {
                "sid": {"type": "string", "minLength": 1},
                "chunk_id": {"type": "string", "minLength": 1},
                "doc_id": {"type": "string", "minLength": 1},
                "page": {"type": "integer", "minimum": 1},
                "start": {"type": "integer", "minimum": 0},
                "end": {"type": "integer", "minimum": 1},
                "text": {"type": "string", "minLength": 1},
                "sha1": {"type": "string", "minLength": 1},
            },
        },
        "neg_entry": {
            "type": "object",
            "additionalProperties": False,
            "required": ["chunk_id", "rank", "score", "label"],
            "properties": {
                "chunk_id": {"type": "string", "minLength": 1},
                "rank": {"type": "integer", "minimum": 1},
                "score": {"type": "number"},
                "label": {"enum": list(NEG_LABELS)},
            },
        },
    },
    "allOf": [
        # A6 (LCWA range-closed negative): closure evidence span required, neg_certificate present, non-empty nuggets
        {
            "if": {"properties": {"archetype": {"const": "A6"}}, "required": ["archetype"]},
            "then": {
                "properties": {
                    "spans": {"type": "array", "minItems": 1},
                    "nuggets": {"type": "array", "minItems": 1},
                    "proof_groups": {"type": "array", "minItems": 1},
                    "neg_certificate": {"type": "array", "minItems": 1},
                },
            },
        },
        # A7 (Cross-doc conflict / revision): >= 2 distinct evidence spans
        {
            "if": {"properties": {"archetype": {"const": "A7"}}, "required": ["archetype"]},
            "then": {
                "properties": {
                    "spans": {"type": "array", "minItems": 2},
                    "nuggets": {"type": "array", "minItems": 1},
                    "proof_groups": {"type": "array", "minItems": 1},
                },
            },
        },
        # A8 (Near-miss UNKNOWN): empty nuggets/spans/proof_groups, UNKNOWN_ABSTAIN, neg_certificate with NEAR_MISS (post-G3) or null (pre-G3)
        {
            "if": {"properties": {"archetype": {"const": "A8"}}, "required": ["archetype"]},
            "then": {
                "properties": {
                    "expected_state": {"const": "UNKNOWN_ABSTAIN"},
                    "nuggets": {"type": "array", "maxItems": 0},
                    "spans": {"type": "array", "maxItems": 0},
                    "proof_groups": {"type": "array", "maxItems": 0},
                    "neg_certificate": {
                        "type": "array",
                        "minItems": 1,
                        "contains": {
                            "type": "object",
                            "properties": {"label": {"enum": ["NEAR_MISS", None]}},
                            "required": ["label"],
                        },
                    },
                },
            },
        },
        # A1..A5: positive evidence and nuggets required
        {
            "if": {
                "properties": {"archetype": {"enum": ["A1", "A2", "A3", "A4", "A5"]}},
                "required": ["archetype"],
            },
            "then": {
                "properties": {
                    "spans": {"type": "array", "minItems": 1},
                    "nuggets": {"type": "array", "minItems": 1},
                    "proof_groups": {"type": "array", "minItems": 1},
                },
            },
        },
    ],
}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _non_empty_str(v: Any) -> bool:
    return isinstance(v, str) and len(v.strip()) > 0


def validate(record: dict[str, Any], *, strict_qc: bool | None = None) -> list[str]:
    """Validate an item record against ITEM_SCHEMA and cross-field / conditional invariants.

    Returns a list of human-readable error strings (empty list == valid).

    Args:
        record: Parsed JSON dict of a single candidate or final dataset item.
        strict_qc: When True, enforces post-QC rules (e.g., A8 must have at least one
            explicit `"NEAR_MISS"` label in `neg_certificate`, no `LEAK` labels, and
            `tier`/`sni` populated). When None (default), post-QC A8 `NEAR_MISS` check
            auto-activates once any `neg_certificate` entry has a non-null label or
            `tier` is not None; for raw candidates where all labels are still `None`,
            pre-QC unlabeled `neg_certificate` entries are accepted unless `strict_qc=True`.
    """
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["record must be a JSON object (dict)"]

    required = set(ITEM_SCHEMA["required"])
    allowed = set(ITEM_SCHEMA["properties"].keys())
    missing = sorted(required - set(record.keys()))
    extra = sorted(set(record.keys()) - allowed)
    if missing:
        errors.append(f"missing required fields: {missing}")
    if extra:
        errors.append(f"unexpected top-level fields: {extra}")

    qid = record.get("qid")
    if "qid" in record and not _non_empty_str(qid):
        errors.append("qid must be a non-empty string")

    arch = record.get("archetype")
    if "archetype" in record and arch not in ARCHETYPES:
        errors.append(f"archetype must be one of {ARCHETYPES}, got {arch!r}")

    if "question" in record and not _non_empty_str(record.get("question")):
        errors.append("question must be a non-empty string")

    # scope
    scope = record.get("scope")
    if "scope" in record:
        if not isinstance(scope, dict):
            errors.append("scope must be an object")
        else:
            req_scope = {"subject", "predicate", "as_of", "conditions"}
            miss_s = sorted(req_scope - set(scope.keys()))
            extra_s = sorted(set(scope.keys()) - req_scope)
            if miss_s:
                errors.append(f"scope missing fields: {miss_s}")
            if extra_s:
                errors.append(f"scope unexpected fields: {extra_s}")
            for k in ("subject", "predicate", "as_of"):
                if k in scope and scope[k] is not None and not isinstance(scope[k], str):
                    errors.append(f"scope.{k} must be string or null")
            conds = scope.get("conditions")
            if "conditions" in scope:
                if not isinstance(conds, list) or not all(isinstance(c, str) for c in conds):
                    errors.append("scope.conditions must be a list of strings")

    exp_state = record.get("expected_state")
    if "expected_state" in record and exp_state not in EXPECTED_STATES:
        errors.append(f"expected_state must be one of {EXPECTED_STATES}, got {exp_state!r}")

    if "reference_answer" in record and not isinstance(record.get("reference_answer"), str):
        errors.append("reference_answer must be a string")

    # spans
    spans = record.get("spans")
    span_ids: set[str] = set()
    span_texts: list[str] = []
    if "spans" in record:
        if not isinstance(spans, list):
            errors.append("spans must be a list")
            spans = []
        else:
            req_sp = {"sid", "chunk_id", "doc_id", "page", "start", "end", "text", "sha1"}
            for i, sp in enumerate(spans):
                if not isinstance(sp, dict):
                    errors.append(f"spans[{i}] must be an object")
                    continue
                miss_sp = sorted(req_sp - set(sp.keys()))
                extra_sp = sorted(set(sp.keys()) - req_sp)
                if miss_sp:
                    errors.append(f"spans[{i}] missing fields: {miss_sp}")
                if extra_sp:
                    errors.append(f"spans[{i}] unexpected fields: {extra_sp}")
                sid = sp.get("sid")
                if not _non_empty_str(sid):
                    errors.append(f"spans[{i}].sid must be a non-empty string")
                elif sid in span_ids:
                    errors.append(f"spans[{i}].sid duplicate: {sid!r}")
                else:
                    span_ids.add(sid)
                for sk in ("chunk_id", "doc_id", "text", "sha1"):
                    if sk in sp and not _non_empty_str(sp.get(sk)):
                        errors.append(f"spans[{i}].{sk} must be a non-empty string")
                if "page" in sp and (not _is_int(sp["page"]) or sp["page"] < 1):
                    errors.append(f"spans[{i}].page must be an integer >= 1")
                start, end = sp.get("start"), sp.get("end")
                if "start" in sp and (not _is_int(start) or start < 0):
                    errors.append(f"spans[{i}].start must be an integer >= 0")
                if "end" in sp and (not _is_int(end) or end < 1):
                    errors.append(f"spans[{i}].end must be an integer >= 1")
                if _is_int(start) and _is_int(end):
                    if end <= start:
                        errors.append(f"spans[{i}].end ({end}) must be > start ({start})")
                    elif isinstance(sp.get("text"), str) and len(sp["text"]) != (end - start):
                        errors.append(
                            f"spans[{i}] length mismatch: len(text)={len(sp['text'])} != end-start={end - start}"
                        )
                if isinstance(sp.get("text"), str):
                    span_texts.append(sp["text"].strip())

    # nuggets
    nuggets = record.get("nuggets")
    nugget_ids: set[str] = set()
    if "nuggets" in record:
        if not isinstance(nuggets, list):
            errors.append("nuggets must be a list")
            nuggets = []
        else:
            req_ng = {"nid", "kind", "value", "unit", "comparator", "polarity", "vital", "span_ids"}
            for i, ng in enumerate(nuggets):
                if not isinstance(ng, dict):
                    errors.append(f"nuggets[{i}] must be an object")
                    continue
                miss_ng = sorted(req_ng - set(ng.keys()))
                extra_ng = sorted(set(ng.keys()) - req_ng)
                if miss_ng:
                    errors.append(f"nuggets[{i}] missing fields: {miss_ng}")
                if extra_ng:
                    errors.append(f"nuggets[{i}] unexpected fields: {extra_ng}")
                nid = ng.get("nid")
                if not _non_empty_str(nid):
                    errors.append(f"nuggets[{i}].nid must be a non-empty string")
                elif nid in nugget_ids:
                    errors.append(f"nuggets[{i}].nid duplicate: {nid!r}")
                else:
                    nugget_ids.add(nid)
                if "kind" in ng and ng.get("kind") not in NUGGET_KINDS:
                    errors.append(f"nuggets[{i}].kind invalid: {ng.get('kind')!r}")
                if "value" in ng and not _non_empty_str(ng.get("value")):
                    errors.append(f"nuggets[{i}].value must be a non-empty string")
                if "unit" in ng and ng.get("unit") is not None and not isinstance(ng.get("unit"), str):
                    errors.append(f"nuggets[{i}].unit must be string or null")
                if "comparator" in ng and ng.get("comparator") not in COMPARATORS:
                    errors.append(f"nuggets[{i}].comparator invalid: {ng.get('comparator')!r}")
                if "polarity" in ng and ng.get("polarity") not in POLARITIES:
                    errors.append(f"nuggets[{i}].polarity invalid: {ng.get('polarity')!r}")
                if "vital" in ng and not isinstance(ng.get("vital"), bool):
                    errors.append(f"nuggets[{i}].vital must be boolean")
                sids = ng.get("span_ids")
                if "span_ids" in ng:
                    if not isinstance(sids, list) or len(sids) == 0 or not all(_non_empty_str(x) for x in sids):
                        errors.append(f"nuggets[{i}].span_ids must be a non-empty list of span ids")
                    else:
                        unknown = [x for x in sids if x not in span_ids]
                        if unknown:
                            errors.append(f"nuggets[{i}].span_ids reference unknown spans: {unknown}")

    # proof_groups
    pgs = record.get("proof_groups")
    if "proof_groups" in record:
        if not isinstance(pgs, list):
            errors.append("proof_groups must be a list")
            pgs = []
        else:
            for i, grp in enumerate(pgs):
                if not isinstance(grp, list) or len(grp) == 0 or not all(_non_empty_str(x) for x in grp):
                    errors.append(f"proof_groups[{i}] must be a non-empty list of span ids")
                else:
                    unknown = [x for x in grp if x not in span_ids]
                    if unknown:
                        errors.append(f"proof_groups[{i}] references unknown spans: {unknown}")

    # neg_certificate
    neg_cert = record.get("neg_certificate")
    if "neg_certificate" in record and neg_cert is not None:
        if not isinstance(neg_cert, list):
            errors.append("neg_certificate must be a list or null")
            neg_cert = None
        else:
            req_nc = {"chunk_id", "rank", "score", "label"}
            for i, nc in enumerate(neg_cert):
                if not isinstance(nc, dict):
                    errors.append(f"neg_certificate[{i}] must be an object")
                    continue
                miss_nc = sorted(req_nc - set(nc.keys()))
                extra_nc = sorted(set(nc.keys()) - req_nc)
                if miss_nc:
                    errors.append(f"neg_certificate[{i}] missing fields: {miss_nc}")
                if extra_nc:
                    errors.append(f"neg_certificate[{i}] unexpected fields: {extra_nc}")
                if "chunk_id" in nc and not _non_empty_str(nc.get("chunk_id")):
                    errors.append(f"neg_certificate[{i}].chunk_id must be a non-empty string")
                if "rank" in nc and (not _is_int(nc["rank"]) or nc["rank"] < 1):
                    errors.append(f"neg_certificate[{i}].rank must be an integer >= 1")
                if "score" in nc and not _is_num(nc["score"]):
                    errors.append(f"neg_certificate[{i}].score must be a number")
                if "label" in nc and nc.get("label") not in NEG_LABELS:
                    errors.append(f"neg_certificate[{i}].label invalid: {nc.get('label')!r}")

    # gen
    gen = record.get("gen")
    if "gen" in record:
        if not isinstance(gen, dict):
            errors.append("gen must be an object")
        else:
            req_gen = {"model", "anchor_type", "anchor_chunk", "prompt_sha1"}
            miss_g = sorted(req_gen - set(gen.keys()))
            if miss_g:
                errors.append(f"gen missing fields: {miss_g}")
            for gk in ("model", "anchor_type", "prompt_sha1"):
                if gk in gen and not _non_empty_str(gen.get(gk)):
                    errors.append(f"gen.{gk} must be a non-empty string")
            if "anchor_chunk" in gen and gen["anchor_chunk"] is not None and not _non_empty_str(gen["anchor_chunk"]):
                errors.append("gen.anchor_chunk must be a non-empty string or null")

    # tier & sni
    tier = record.get("tier")
    if "tier" in record and tier is not None:
        if not _is_int(tier) or tier not in (1, 2, 3):
            errors.append(f"tier must be 1, 2, 3, or null, got {tier!r}")

    sni = record.get("sni")
    if "sni" in record and sni is not None:
        if not _is_num(sni) or not (0.0 <= float(sni) <= 1.0):
            errors.append(f"sni must be a number in [0.0, 1.0] or null, got {sni!r}")

    # qc
    qc = record.get("qc")
    if "qc" in record:
        if not isinstance(qc, dict):
            errors.append("qc must be an object")
        else:
            req_qc = {"g1", "g2", "g3", "g4", "g5"}
            miss_q = sorted(req_qc - set(qc.keys()))
            if miss_q:
                errors.append(f"qc missing fields: {miss_q}")
            for qk in req_qc:
                if qk in qc and qc[qk] is not None and not isinstance(qc[qk], (bool, str, dict)):
                    errors.append(f"qc.{qk} must be bool, string, object, or null")

    # ───────── Conditional Archetype Rules (TASKS/EVAL2.md) ─────────
    if isinstance(spans, list) and isinstance(nuggets, list) and isinstance(pgs, list):
        if arch == "A8":
            if exp_state != "UNKNOWN_ABSTAIN":
                errors.append(f"A8 requires expected_state=='UNKNOWN_ABSTAIN', got {exp_state!r}")
            if len(nuggets) != 0:
                errors.append("A8 requires nuggets to be empty")
            if len(spans) != 0:
                errors.append("A8 requires spans to be empty")
            if len(pgs) != 0:
                errors.append("A8 requires proof_groups to be empty")
            if not isinstance(neg_cert, list) or len(neg_cert) == 0:
                errors.append("A8 requires a non-empty neg_certificate")
            else:
                labels = [nc.get("label") for nc in neg_cert if isinstance(nc, dict)]
                any_labeled = any(lbl is not None for lbl in labels)
                qc_g3_done = isinstance(qc, dict) and qc.get("g3") not in (None, "pending")
                enforce_post_qc = strict_qc if strict_qc is not None else (any_labeled or tier is not None or qc_g3_done)
                if enforce_post_qc:
                    if "NEAR_MISS" not in labels:
                        errors.append("A8 requires at least one NEAR_MISS in neg_certificate")
                    if "LEAK" in labels:
                        errors.append("A8 cannot pass QC with LEAK in neg_certificate")

        elif arch == "A6":
            if len(spans) < 1:
                errors.append("A6 requires at least one closure evidence span")
            if len(nuggets) < 1:
                errors.append("A6 requires at least one nugget")
            if len(pgs) < 1:
                errors.append("A6 requires at least one proof_group")
            if not isinstance(neg_cert, list) or len(neg_cert) == 0:
                errors.append("A6 requires a non-empty neg_certificate")
            elif strict_qc or (isinstance(qc, dict) and qc.get("g3") is True) or tier is not None:
                labels = [nc.get("label") for nc in neg_cert if isinstance(nc, dict)]
                if "LEAK" in labels:
                    errors.append("A6 cannot pass QC with LEAK in neg_certificate")

        elif arch == "A7":
            if len(spans) < 2:
                errors.append("A7 requires at least 2 spans with differing values")
            else:
                if len(set(span_texts)) < 2:
                    errors.append("A7 requires spans with at least 2 distinct texts/values")
                nug_vals = {ng.get("value", "").strip() for ng in nuggets if isinstance(ng, dict) and _non_empty_str(ng.get("value"))}
                if len(nuggets) >= 2 and len(nug_vals) < 2:
                    errors.append("A7 nuggets must represent at least 2 distinct conflicting/revised values")
            if len(nuggets) < 1:
                errors.append("A7 requires at least one nugget")
            if len(pgs) < 1:
                errors.append("A7 requires at least one proof_group")

        elif arch in ("A1", "A2", "A3", "A4", "A5"):
            if len(spans) < 1:
                errors.append(f"{arch} requires at least one span")
            if len(nuggets) < 1:
                errors.append(f"{arch} requires at least one nugget")
            if len(pgs) < 1:
                errors.append(f"{arch} requires at least one proof_group")

    if strict_qc:
        if tier not in (1, 2, 3):
            errors.append("strict_qc requires tier in {1, 2, 3}")
        if sni is None:
            errors.append("strict_qc requires sni to be populated")

    return errors


def validate_jsonl(path: Path, *, strict_qc: bool | None = None) -> dict[str, list[str]]:
    """Validate every record in a JSONL file. Returns `{qid_or_line: [errors]}` for invalid rows only."""
    path = Path(path)
    failures: dict[str, list[str]] = {}
    seen_qids: set[str] = set()
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as e:
            failures[f"line:{lineno}"] = [f"invalid JSON: {e}"]
            continue
        errs = validate(rec, strict_qc=strict_qc)
        qid = rec.get("qid") if isinstance(rec, dict) else None
        key = str(qid) if _non_empty_str(qid) else f"line:{lineno}"
        if _non_empty_str(qid):
            if qid in seen_qids:
                errs.append(f"duplicate qid across file: {qid!r}")
            seen_qids.add(qid)
        if errs:
            failures[key] = errs
    return failures
