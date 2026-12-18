"""Gatekeeper: schema check -> span round-trip -> entity upsert -> 6-way routing.

Status rules
------------
* NEW / SPECIFICITY_OVERRIDE / CORROBORATION / IDEMPOTENT_REPLAY: claim ACTIVE.
* SUPERSEDE: incoming valid_from is later than an existing ACTIVE claim with the same
  (subject, prop, scope) and a different value -> old claim becomes SUPERSEDED
  (valid_to = incoming valid_from), incoming is ACTIVE.
* CONFLICT: a *functional* property gets a different value for the same
  (subject, prop, scope) with no newer valid_from. Both the existing claim and the
  incoming claim are set to status CONFLICT (incoming is stored, with its provenance,
  route=CONFLICT) and a conflict_queue row is opened (existing_claim_id + incoming_json).
  Answer layers must treat CONFLICT claims as "disputed" (show both with sources).
* SPECIFICITY_OVERRIDE: incoming has a non-empty scope that is more specific than an
  existing claim's scope (existing scope '' or a substring of the incoming scope) with a
  different value. Both stay ACTIVE; the narrower scope wins for that scope.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata

from kms.models import ClaimCandidate, CoverageCandidate, EntityRef, GateDecision

_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


# ───────── helpers ─────────
def norm_alias(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip().lower()


def slugify(s: str) -> str:
    s = norm_alias(s)
    s = re.sub(r"[^\w]+", "_", s, flags=re.UNICODE).strip("_")
    return s or hashlib.sha1(s.encode()).hexdigest()[:8]


def _ws_norm_with_map(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace runs to one space (stripped); return map norm_idx -> orig_idx."""
    out: list[str] = []
    idx: list[int] = []
    prev_space = True  # drops leading whitespace
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                idx.append(i)
            prev_space = True
        else:
            out.append(ch)
            idx.append(i)
            prev_space = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def locate_quote(chunk_text: str, quote: str) -> tuple[int, int] | None:
    """Offsets (start, end) of quote inside chunk_text after whitespace normalisation, or None."""
    nq, _ = _ws_norm_with_map(quote)
    if not nq:
        return None
    nt, m = _ws_norm_with_map(chunk_text)
    pos = nt.find(nq)
    if pos < 0:
        return None
    return m[pos], m[pos + len(nq) - 1] + 1


def _numbers(s: str) -> set[float]:
    out = set()
    for m in _NUM_RE.findall(s):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _value_key(c: ClaimCandidate) -> str:
    if c.object is not None:
        return "o:" + (c.object.entity_id or f"{c.object.class_id}:{slugify(c.object.canonical_label or c.object.label)}")
    if c.value_num is not None:
        return "n:" + repr(float(c.value_num)) + "|" + norm_alias(c.unit or "")
    return "t:" + norm_alias(c.value_text or "")


def make_claim_id(subject_id: str, prop_id: str, value_key: str, scope: str) -> str:
    h = hashlib.sha1(f"{subject_id}|{prop_id}|{value_key}|{norm_alias(scope)}".encode()).hexdigest()
    return "C" + h[:10]


def _class_ancestors(conn, class_id: str) -> list[str]:
    out, seen, cur = [], set(), class_id
    while cur and cur not in seen:
        seen.add(cur)
        out.append(cur)
        row = conn.execute("SELECT parent_id FROM onto_class WHERE class_id=?", (cur,)).fetchone()
        cur = row["parent_id"] if row else None
    return out


def _is_subclass(conn, class_id: str, ancestor: str) -> bool:
    return ancestor in _class_ancestors(conn, class_id)


def upsert_entity(conn, ref: EntityRef) -> str:
    """Create entity if missing; register aliases. Returns entity_id."""
    label = (ref.canonical_label or ref.label).strip()
    eid = ref.entity_id or f"{ref.class_id}:{slugify(label)}"
    row = conn.execute("SELECT entity_id FROM entity WHERE entity_id=?", (eid,)).fetchone()
    if row is None:
        conn.execute("INSERT INTO entity(entity_id,label,class_id) VALUES(?,?,?)", (eid, label, ref.class_id))
    for a in {ref.label, ref.canonical_label, label}:
        if a and norm_alias(a):
            conn.execute("INSERT OR IGNORE INTO entity_alias(alias,entity_id) VALUES(?,?)", (norm_alias(a), eid))
    return eid


def _reject(conn, cand, reason: str, detail: str) -> GateDecision:
    conn.execute("INSERT INTO rejected_claim(incoming_json,reason) VALUES(?,?)", (cand.model_dump_json(), reason))
    return GateDecision(route=None, rejected_reason=reason, detail=detail)


# ───────── step 1: schema ─────────
def _check_schema(conn, c: ClaimCandidate) -> str | None:
    prop = conn.execute("SELECT * FROM onto_property WHERE prop_id=?", (c.prop_id,)).fetchone()
    if prop is None:
        return f"unknown prop_id {c.prop_id}"
    for ref, role in ((c.subject, "subject"),) + (((c.object, "object"),) if c.object else ()):
        if conn.execute("SELECT 1 FROM onto_class WHERE class_id=?", (ref.class_id,)).fetchone() is None:
            return f"unknown class {ref.class_id} for {role}"
    if prop["domain"] and not _is_subclass(conn, c.subject.class_id, prop["domain"]):
        return f"subject class {c.subject.class_id} not under domain {prop['domain']}"
    if prop["kind"] == "object":
        if c.object is None:
            return "object property requires object"
        if c.value_text is not None or c.value_num is not None:
            return "object property must not carry a literal value"
        if not _is_subclass(conn, c.object.class_id, prop["range"]):
            return f"object class {c.object.class_id} not under range {prop['range']}"
    else:
        if c.object is not None:
            return "datatype property must not have object"
        if c.value_text is None and c.value_num is None:
            return "datatype property requires value_text or value_num"
    return None


# ───────── step 2: span round trip ─────────
def _check_span(conn, c: ClaimCandidate):
    """Returns (reason, detail, span_start, span_end, doc_id)."""
    ch = conn.execute("SELECT doc_id,text,char_start FROM chunk WHERE chunk_id=?", (c.evidence.chunk_id,)).fetchone()
    if ch is None:
        return "FAIL_QUOTE_NOT_FOUND", f"chunk {c.evidence.chunk_id} not found", 0, 0, None
    loc = locate_quote(ch["text"], c.evidence.quote)
    if loc is None:
        return "FAIL_QUOTE_NOT_FOUND", "quote not a substring of chunk text", 0, 0, None
    qnums = _numbers(c.evidence.quote)
    need: set[float] = set()
    if c.value_num is not None:
        need.add(float(c.value_num))
    if c.value_text:
        need |= _numbers(c.value_text)
    missing = {n for n in need if n not in qnums}
    if missing:
        return "FAIL_VALUE_NOT_IN_QUOTE", f"numbers {sorted(missing)} not in quote", 0, 0, None
    return None, "", ch["char_start"] + loc[0], ch["char_start"] + loc[1], ch["doc_id"]


# ───────── main entry ─────────
def ingest_claim(conn: sqlite3.Connection, cand: ClaimCandidate) -> GateDecision:
    conn.execute("SAVEPOINT gate")
    try:
        reason = _check_schema(conn, cand)
        if reason:
            conn.execute("ROLLBACK TO gate")
            d = _reject(conn, cand, "FAIL_SCHEMA", reason)
            conn.execute("RELEASE gate")
            return d
        why, detail, s0, s1, doc_id = _check_span(conn, cand)
        if why:
            conn.execute("ROLLBACK TO gate")
            d = _reject(conn, cand, why, detail)
            conn.execute("RELEASE gate")
            return d
        decision = _route(conn, cand, s0, s1, doc_id)
        conn.execute("RELEASE gate")
        return decision
    except Exception:
        conn.execute("ROLLBACK TO gate")
        conn.execute("RELEASE gate")
        raise


def _add_provenance(conn, claim_id, c: ClaimCandidate, doc_id, s0, s1, role) -> bool:
    cur = conn.execute(
        """INSERT OR IGNORE INTO claim_provenance
           (claim_id,chunk_id,doc_id,role,quote,span_start,span_end,verified,extractor)
           VALUES(?,?,?,?,?,?,?,1,?)""",
        (claim_id, c.evidence.chunk_id, doc_id, role, c.evidence.quote, s0, s1, c.extractor),
    )
    return cur.rowcount > 0


def _insert_claim(conn, claim_id, sid, oid, c, route, status):
    conn.execute(
        """INSERT INTO claim(claim_id,subject_id,prop_id,object_id,value_text,value_num,unit,scope,
             condition_text,has_unmodeled_condition,valid_from,valid_to,status,route,confidence,independent_sources)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
        (claim_id, sid, c.prop_id, oid, c.value_text, c.value_num, c.unit, c.scope,
         c.condition_text, 1 if c.condition_text else 0, c.valid_from, c.valid_to, status, route, c.confidence),
    )


def _more_specific(new_scope: str, old_scope: str) -> bool:
    n, o = norm_alias(new_scope), norm_alias(old_scope)
    return bool(n) and n != o and (o == "" or o in n)


def _route(conn, c: ClaimCandidate, s0: int, s1: int, doc_id: str) -> GateDecision:
    sid = upsert_entity(conn, c.subject)
    oid = upsert_entity(conn, c.object) if c.object else None
    claim_id = make_claim_id(sid, c.prop_id, _value_key(c), c.scope)
    prop = conn.execute("SELECT functional FROM onto_property WHERE prop_id=?", (c.prop_id,)).fetchone()

    # same fact already present -> replay / corroboration
    ex = conn.execute("SELECT claim_id,status FROM claim WHERE claim_id=?", (claim_id,)).fetchone()
    if ex:
        docs = {r["doc_id"] for r in conn.execute("SELECT doc_id FROM claim_provenance WHERE claim_id=?", (claim_id,))}
        if doc_id in docs:
            _add_provenance(conn, claim_id, c, doc_id, s0, s1, "CORROBORATION")  # extra span, no count change
            return GateDecision(route="IDEMPOTENT_REPLAY", claim_id=claim_id, detail="same value, same document")
        _add_provenance(conn, claim_id, c, doc_id, s0, s1, "CORROBORATION")
        conn.execute("UPDATE claim SET independent_sources=independent_sources+1 WHERE claim_id=?", (claim_id,))
        return GateDecision(route="CORROBORATION", claim_id=claim_id, detail=f"new independent source {doc_id}")

    # other claims for (subject, prop): same / different scope
    others = conn.execute(
        "SELECT * FROM claim WHERE subject_id=? AND prop_id=? AND status IN ('ACTIVE','CONFLICT')", (sid, c.prop_id)
    ).fetchall()
    same_scope = [r for r in others if norm_alias(r["scope"]) == norm_alias(c.scope)]
    broader = [r for r in others if _more_specific(c.scope, r["scope"])]

    if same_scope:
        newer = [r for r in same_scope if c.valid_from and (not r["valid_from"] or c.valid_from > r["valid_from"])]
        if newer and len(newer) == len(same_scope):
            for r in newer:
                conn.execute("UPDATE claim SET status='SUPERSEDED', valid_to=COALESCE(valid_to,?) WHERE claim_id=?",
                             (c.valid_from, r["claim_id"]))
            _insert_claim(conn, claim_id, sid, oid, c, "SUPERSEDE", "ACTIVE")
            _add_provenance(conn, claim_id, c, doc_id, s0, s1, "PRIMARY")
            return GateDecision(route="SUPERSEDE", claim_id=claim_id,
                                detail="supersedes " + ",".join(r["claim_id"] for r in newer))
        if prop["functional"]:
            first = same_scope[0]
            _insert_claim(conn, claim_id, sid, oid, c, "CONFLICT", "CONFLICT")
            _add_provenance(conn, claim_id, c, doc_id, s0, s1, "PRIMARY")
            conn.execute("UPDATE claim SET status='CONFLICT' WHERE claim_id IN (%s)"
                         % ",".join("?" * len(same_scope)), [r["claim_id"] for r in same_scope])
            conn.execute("INSERT INTO conflict_queue(existing_claim_id,incoming_json,reason) VALUES(?,?,?)",
                         (first["claim_id"], c.model_dump_json(),
                          f"functional prop {c.prop_id} has different value in same scope; incoming claim {claim_id}"))
            return GateDecision(route="CONFLICT", claim_id=claim_id, detail=f"conflicts with {first['claim_id']}")
    elif broader:
        _insert_claim(conn, claim_id, sid, oid, c, "SPECIFICITY_OVERRIDE", "ACTIVE")
        _add_provenance(conn, claim_id, c, doc_id, s0, s1, "PRIMARY")
        return GateDecision(route="SPECIFICITY_OVERRIDE", claim_id=claim_id,
                            detail="narrower scope than " + ",".join(r["claim_id"] for r in broader))

    _insert_claim(conn, claim_id, sid, oid, c, "NEW", "ACTIVE")
    _add_provenance(conn, claim_id, c, doc_id, s0, s1, "PRIMARY")
    return GateDecision(route="NEW", claim_id=claim_id)


# ───────── coverage (LCWA) ─────────
def ingest_coverage(conn: sqlite3.Connection, cov: CoverageCandidate) -> None:
    conn.execute("SAVEPOINT cov")
    try:
        if conn.execute("SELECT 1 FROM onto_property WHERE prop_id=?", (cov.prop_id,)).fetchone() is None \
                or conn.execute("SELECT 1 FROM onto_class WHERE class_id=?", (cov.owner.class_id,)).fetchone() is None:
            conn.execute("INSERT INTO rejected_claim(incoming_json,reason) VALUES(?,?)",
                         (cov.model_dump_json(), "FAIL_SCHEMA"))
        else:
            ch = conn.execute("SELECT text FROM chunk WHERE chunk_id=?", (cov.evidence.chunk_id,)).fetchone()
            if ch is None or locate_quote(ch["text"], cov.evidence.quote) is None:
                conn.execute("INSERT INTO rejected_claim(incoming_json,reason) VALUES(?,?)",
                             (cov.model_dump_json(), "FAIL_QUOTE_NOT_FOUND"))
            else:
                oid = upsert_entity(conn, cov.owner)
                ex = conn.execute(
                    "SELECT coverage_id FROM coverage_statement WHERE owner_id=? AND prop_id=? AND scope=? AND evidence_chunk_id=?",
                    (oid, cov.prop_id, cov.scope, cov.evidence.chunk_id)).fetchone()
                if ex:
                    conn.execute("UPDATE coverage_statement SET is_exhaustive=? WHERE coverage_id=?",
                                 (int(cov.is_exhaustive), ex["coverage_id"]))
                else:
                    conn.execute(
                        """INSERT INTO coverage_statement(owner_id,prop_id,scope,is_exhaustive,evidence_chunk_id,approved_by)
                           VALUES(?,?,?,?,?,NULL)""",
                        (oid, cov.prop_id, cov.scope, int(cov.is_exhaustive), cov.evidence.chunk_id))
        conn.execute("RELEASE cov")
    except Exception:
        conn.execute("ROLLBACK TO cov")
        conn.execute("RELEASE cov")
        raise
