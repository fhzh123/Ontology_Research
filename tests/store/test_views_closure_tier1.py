import pytest

from kms.models import ClaimCandidate, EntityRef, Evidence
from kms.store.closure import rebuild_closure
from kms.store.gatekeeper import ingest_claim
from kms.store.tier1 import describe_schema, facts, find_entities
from kms.store.views import build_semantic_views

KRX = EntityRef(label="KRX", class_id="Exchange", canonical_label="한국거래소")
NXT = EntityRef(label="NXT", class_id="Exchange", canonical_label="넥스트레이드")
REG = EntityRef(label="정규장", class_id="TradingSession")
PRE = EntityRef(label="프리마켓", class_id="TradingSession")


def seed(conn):
    ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="startTime", value_text="09:00",
                                      evidence=Evidence(chunk_id="D01:p001:001", quote="09:00부터")))
    ingest_claim(conn, ClaimCandidate(subject=PRE, prop_id="startTime", value_text="08:00",
                                      evidence=Evidence(chunk_id="D01:p002:001", quote="08:00 ~ 08:50")))
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="hasSession", object=REG,
                                      evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규장은")))
    ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="partOf", object=KRX,
                                      evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규장은")))
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="limitPct", value_num=30.0, unit="%",
                                      value_text="30%", evidence=Evidence(chunk_id="D01:p002:001", quote="08:00 ~ 08:50")))


def test_closure_and_inheritance(conn):
    seed(conn)
    # limitPct quote lacks 30 -> rejected; add a valid inherited fact on KRX
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="description", value_text="09:00 시장",
                                      evidence=Evidence(chunk_id="D01:p001:001", quote="09:00부터")))
    n = rebuild_closure(conn)
    assert n >= 3
    assert conn.execute("SELECT depth FROM entity_closure WHERE ancestor_id='Exchange:한국거래소' AND descendant_id='TradingSession:정규장'").fetchone()[0] == 1
    fs = facts(conn, "TradingSession:정규장")
    inh = [f for f in fs if f["inherited_from"]]
    assert inh and inh[0]["inherited_from"] == "Exchange:한국거래소" and inh[0]["sources"]
    assert facts(conn, "TradingSession:정규장", "startTime")[0]["value_text"] == "09:00"


def test_closure_cycle(conn):
    seed(conn)
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="partOf", object=REG,
                                      evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규장은")))
    with pytest.raises(ValueError):
        rebuild_closure(conn)


def test_views_and_describe(conn):
    seed(conn)
    names = build_semantic_views(conn)
    assert {"v_fact", "v_conflict", "v_provenance", "v_trading_session", "v_exchange"} <= set(names)
    row = conn.execute("SELECT * FROM v_trading_session WHERE label='정규장'").fetchone()
    assert row["start_time"] == "09:00"
    f = conn.execute("SELECT * FROM v_fact WHERE property='시작시각' AND subject_label='정규장'").fetchone()
    assert f["doc_ids"] == "D01" and f["pages"] == "D01:p1" and f["sources"] == 1
    assert conn.execute("SELECT COUNT(*) FROM v_provenance").fetchone()[0] >= 3
    build_semantic_views(conn)  # idempotent rebuild
    txt = describe_schema(conn)
    assert "VIEW v_fact" in txt and "start_time" in txt and "'09:00'" in txt


def test_find_entities(conn):
    seed(conn)
    r = find_entities(conn, "krx")
    assert r[0]["entity_id"] == "Exchange:한국거래소" and r[0]["score"] == 1.0
    r = find_entities(conn, "정규장은 몇 시에 시작해?")
    assert r[0]["entity_id"] == "TradingSession:정규장"
    assert find_entities(conn, "") == []
