from kms.models import ClaimCandidate, CoverageCandidate, EntityRef, Evidence
from kms.store.gatekeeper import ingest_claim, ingest_coverage

KRX = EntityRef(label="KRX", class_id="Exchange", canonical_label="한국거래소")
REG = EntityRef(label="정규장", class_id="TradingSession")


def cl(chunk, quote, value_text="09:00", subject=REG, prop="startTime", **kw):
    return ClaimCandidate(subject=subject, prop_id=prop, value_text=value_text,
                          evidence=Evidence(chunk_id=chunk, quote=quote), **kw)


def test_new_and_span(conn):
    d = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지"))
    assert d.route == "NEW"
    r = conn.execute("SELECT * FROM claim_provenance WHERE claim_id=?", (d.claim_id,)).fetchone()
    assert r["span_start"] == 1000 + 9 and r["span_end"] - r["span_start"] == len("09:00부터 15:30까지")
    assert conn.execute("SELECT entity_id FROM entity WHERE label='정규장'").fetchone()[0] == "TradingSession:정규장"


def test_quote_whitespace_normalised(conn):
    d = ingest_claim(conn, cl("D01:p001:001", "15:30까지 운영된다. 단, 공휴일은", value_text="15:30"))
    assert d.route == "NEW"  # double space in chunk vs single in quote


def test_quote_not_found(conn):
    d = ingest_claim(conn, cl("D01:p001:001", "존재하지 않는 문장"))
    assert d.route is None and d.rejected_reason == "FAIL_QUOTE_NOT_FOUND"
    assert conn.execute("SELECT COUNT(*) FROM rejected_claim").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM claim").fetchone()[0] == 0


def test_value_not_in_quote(conn):
    d = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지", value_text="10:00"))
    assert d.rejected_reason == "FAIL_VALUE_NOT_IN_QUOTE"
    d = ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="limitPct", value_num=30.0,
                                          evidence=Evidence(chunk_id="D01:p001:001", quote="09:00부터")))
    assert d.rejected_reason == "FAIL_VALUE_NOT_IN_QUOTE"


def test_schema_failures(conn):
    assert ingest_claim(conn, cl("D01:p001:001", "09:00부터", prop="nope")).rejected_reason == "FAIL_SCHEMA"
    # domain violation: Exchange is not a TradingSession
    assert ingest_claim(conn, cl("D01:p001:001", "09:00부터", subject=KRX)).rejected_reason == "FAIL_SCHEMA"
    # object prop without object
    assert ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="hasSession",
                        evidence=Evidence(chunk_id="D01:p001:001", quote="KRX"))).rejected_reason == "FAIL_SCHEMA"


def test_idempotent_and_corroboration(conn):
    a = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지"))
    b = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지"))
    assert b.route == "IDEMPOTENT_REPLAY" and b.claim_id == a.claim_id
    c = ingest_claim(conn, cl("D01:p002:001", "정규장 시작은 09:00 이다"))  # same doc, other chunk
    assert c.route == "IDEMPOTENT_REPLAY"
    assert conn.execute("SELECT independent_sources FROM claim").fetchone()[0] == 1
    d = ingest_claim(conn, cl("D08:p001:001", "09:00 ~ 15:30"))
    assert d.route == "CORROBORATION" and d.claim_id == a.claim_id
    assert conn.execute("SELECT independent_sources FROM claim").fetchone()[0] == 2


def test_conflict(conn):
    a = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지"))
    b = ingest_claim(conn, cl("D08:p001:001", "15:30 이다", value_text="15:30"))
    assert b.route == "CONFLICT"
    assert conn.execute("SELECT COUNT(*) FROM conflict_queue WHERE status='OPEN'").fetchone()[0] == 1
    st = {r[0]: r[1] for r in conn.execute("SELECT claim_id,status FROM claim")}
    assert st[a.claim_id] == st[b.claim_id] == "CONFLICT"


def test_non_functional_different_value_is_new(conn):
    ingest_claim(conn, cl("D01:p001:001", "09:00부터", prop="description", value_text="09:00 운영"))
    d = ingest_claim(conn, cl("D08:p001:001", "15:30 이다", prop="description", value_text="15:30 종료"))
    assert d.route == "NEW"


def test_specificity_override(conn):
    ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지"))
    d = ingest_claim(conn, cl("D08:p001:001", "09:00 ~ 15:30", value_text="15:30", scope="공휴일전"))
    assert d.route == "SPECIFICITY_OVERRIDE"
    assert {r[0] for r in conn.execute("SELECT status FROM claim")} == {"ACTIVE"}


def test_supersede(conn):
    a = ingest_claim(conn, cl("D01:p001:001", "09:00부터 15:30까지", valid_from="2020-01-01"))
    d = ingest_claim(conn, cl("D08:p001:001", "15:30 이다", value_text="15:30", valid_from="2024-01-01"))
    assert d.route == "SUPERSEDE"
    old = conn.execute("SELECT status,valid_to FROM claim WHERE claim_id=?", (a.claim_id,)).fetchone()
    assert old["status"] == "SUPERSEDED" and old["valid_to"] == "2024-01-01"


def test_object_claim_and_condition(conn):
    d = ingest_claim(conn, ClaimCandidate(
        subject=KRX, prop_id="hasSession", object=REG, condition_text="단, 공휴일은 휴장한다",
        evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규장은")))
    assert d.route == "NEW"
    r = conn.execute("SELECT * FROM claim WHERE claim_id=?", (d.claim_id,)).fetchone()
    assert r["object_id"] == "TradingSession:정규장" and r["has_unmodeled_condition"] == 1
    assert conn.execute("SELECT 1 FROM entity_alias WHERE alias='krx'").fetchone()


def test_coverage(conn):
    cov = CoverageCandidate(owner=KRX, prop_id="hasSession", is_exhaustive=True,
                            evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규장은"))
    ingest_coverage(conn, cov)
    ingest_coverage(conn, cov)
    rows = conn.execute("SELECT * FROM coverage_statement").fetchall()
    assert len(rows) == 1 and rows[0]["approved_by"] is None and rows[0]["is_exhaustive"] == 1
    ingest_coverage(conn, cov.model_copy(update={"evidence": Evidence(chunk_id="D01:p001:001", quote="없음")}))
    assert conn.execute("SELECT COUNT(*) FROM rejected_claim").fetchone()[0] == 1
