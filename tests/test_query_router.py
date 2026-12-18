"""Router smoke tests on a synthetic DB, offline mode (no API key)."""
import dataclasses

import pytest

from kms import llm as llm_mod
from kms.config import get_settings
from kms.models import ClaimCandidate, EntityRef, Evidence
from kms.query.router import answer, retrieve_chunks
from kms.store.closure import rebuild_closure
from kms.store.db import connect, save_tbox
from kms.store.gatekeeper import ingest_claim
from kms.store.views import build_semantic_views
from tests.store.conftest import tbox

TEXT_A = "KRX 정규장은 09:00부터 15:30까지 운영된다."
TEXT_B = "해외주식 소수점 거래는 별도 신청 후 이용할 수 있으며 환전 수수료가 부과된다."


@pytest.fixture
def offline_llm(tmp_path, monkeypatch):
    s = dataclasses.replace(get_settings(), provider="offline", model="offline", cache_dir=tmp_path / "llm")
    monkeypatch.setattr(llm_mod, "_llm", llm_mod.LLMClient(s))


@pytest.fixture
def db(offline_llm):
    c = connect(":memory:")
    save_tbox(c, tbox())
    c.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,sha256,page_count) VALUES('D01','교육A','a.pdf','/x','교육자료','0',2)")
    for cid, page, text, start in (("D01:p001:001", 1, TEXT_A, 0), ("D01:p002:001", 2, TEXT_B, 500)):
        c.execute("INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,text,char_start,char_end) VALUES(?,?,?,?,?,?,?,?)",
                  (cid, "D01", page, 1, "paragraph", text, start, start + len(text)))
        c.execute("INSERT INTO chunk_fts(chunk_id,text) VALUES(?,?)", (cid, text))
    ingest_claim(c, ClaimCandidate(
        subject=EntityRef(label="정규장", class_id="TradingSession"), prop_id="startTime", value_text="09:00",
        evidence=Evidence(chunk_id="D01:p001:001", quote="09:00부터 15:30까지")))
    rebuild_closure(c)
    build_semantic_views(c)
    return c


def test_t1_fact(db):
    a = answer(db, "정규장 시작시각은?", log=False)
    assert a.tier == "T1-facts" and "09:00" in a.answer
    assert a.citations and a.citations[0].doc_id == "D01" and a.citations[0].page == 1
    assert "09:00" in a.citations[0].quote


def test_t3_retrieval(db):
    assert retrieve_chunks(db, "소수점 거래 환전 수수료")[0]["chunk_id"] == "D01:p002:001"
    a = answer(db, "소수점 거래 환전 수수료는 어떻게 되나요", log=False)
    assert a.tier == "T3-retrieval" and a.status == "PARTIAL"
    assert a.citations[0].chunk_id == "D01:p002:001" and a.citations[0].page == 2


def test_unknown(db):
    a = answer(db, "쿼카 사육 방법 알려줘", log=False)
    assert a.status == "UNKNOWN" and a.tier == "T3-retrieval" and not a.citations


def test_logs_qa(db):
    answer(db, "정규장 시작시각은?")
    assert db.execute("SELECT COUNT(*) FROM qa_log").fetchone()[0] == 1
