from kms.models import ClaimCandidate, EntityRef, Evidence
from kms.store.closure import rebuild_closure
from kms.store.gatekeeper import ingest_claim
from kms.store.tier1 import facts_for_question, question_terms
from kms.store.views import build_semantic_views
from kms.v2.evidence import collect_evidence
from tests.store.conftest import conn  # noqa: F401  (fixture)

KRX = EntityRef(label="KRX", class_id="Exchange", canonical_label="한국거래소")
REG = EntityRef(label="정규장", class_id="TradingSession")


def ev(chunk, quote):
    return Evidence(chunk_id=chunk, quote=quote)


def seed(conn):
    ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="startTime", value_text="09:00", evidence=ev("D01:p001:001", "09:00부터 15:30까지")))
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="hasSession", object=REG, evidence=ev("D01:p001:001", "KRX 정규장은")))
    ingest_claim(conn, ClaimCandidate(subject=KRX, prop_id="description", value_text="공휴일 휴장", condition_text="단, 공휴일은 휴장한다",
                                      evidence=ev("D01:p001:001", "단, 공휴일은 휴장한다")))
    ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="partOf", object=KRX, evidence=ev("D01:p001:001", "KRX 정규장은")))
    rebuild_closure(conn)
    build_semantic_views(conn)


def test_terms():
    assert "정규장" in question_terms("정규장은 언제 시작해?") and "무엇인" not in question_terms("무엇인가")


def test_facts_property_aware(conn):
    seed(conn)
    fs = facts_for_question(conn, "정규장 시작시각은?")
    assert fs[0]["prop_id"] == "startTime" and fs[0]["sources"][0]["page"] == 1
    assert len({f["claim_id"] for f in fs}) == len(fs)
    assert facts_for_question(conn, "쿼카 사육") == []


def test_pack_items_and_budget(conn):
    seed(conn)
    p = collect_evidence(conn, "정규장 시작시각은?")
    assert [i.eid for i in p.items] == [f"E{n}" for n in range(1, len(p.items) + 1)]
    first = p.items[0]
    assert first.kind == "fact" and first.doc_id == "D01" and first.page == 1 and "09:00" in first.quote
    assert len({i.claim_id for i in p.items if i.claim_id}) == len([i for i in p.items if i.claim_id])
    assert p.get("E1") is first and "[E1]" in p.to_prompt() and p.ms < 500
    small = collect_evidence(conn, "정규장 시작시각은?", budget_chars=80)
    assert small.chars <= 80 and len(small.items) < len(p.items)


def test_conflict_both_sides(conn):
    seed(conn)
    ingest_claim(conn, ClaimCandidate(subject=REG, prop_id="startTime", value_text="15:30", evidence=ev("D08:p001:001", "15:30 이다")))
    p = collect_evidence(conn, "정규장 시작시각은?")
    vals = [i.text for i in p.items if i.kind in ("fact", "conflict") and "시작시각" in i.text]
    assert any("09:00" in v for v in vals) and any("15:30" in v for v in vals)
    assert all("상충" in v for v in vals)


def test_unknown_empty(conn):
    seed(conn)
    assert collect_evidence(conn, "쿼카 사육 방법").items == []
