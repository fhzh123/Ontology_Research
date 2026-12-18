import json

from kms.compare.rdb import build
from kms.models import ClaimCandidate, EntityRef, Evidence
from kms.store.db import connect, save_tbox
from kms.store.gatekeeper import ingest_claim
from kms.store.views import build_semantic_views
from tests.store.conftest import tbox, TEXT1, TEXT2

REG = EntityRef(label="정규장", class_id="TradingSession")


def make_db(path):
    c = connect(path)
    save_tbox(c, tbox())
    for did, typ in (("D01", "교육자료"), ("D08", "업무매뉴얼")):
        c.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,sha256,page_count) VALUES(?,?,?,?,?,?,?)", (did, did, did, "/x", typ, "0", 1))
    for cid, doc, text in (("D01:p001:001", "D01", TEXT1), ("D08:p001:001", "D08", TEXT2)):
        c.execute("INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,text,char_start,char_end) VALUES(?,?,?,?,?,?,?,?)", (cid, doc, 1, 1, "paragraph", text, 0, len(text)))
    ev = lambda ch, q: Evidence(chunk_id=ch, quote=q)
    ingest_claim(c, ClaimCandidate(subject=REG, prop_id="startTime", value_text="09:00", evidence=ev("D01:p001:001", "09:00부터 15:30까지")))
    ingest_claim(c, ClaimCandidate(subject=REG, prop_id="startTime", value_text="15:30", evidence=ev("D08:p001:001", "15:30 이다")))  # conflict
    ingest_claim(c, ClaimCandidate(subject=REG, prop_id="startTime", value_text="99:99", evidence=ev("D01:p001:001", "09:00부터")))  # rejected
    # same label, different class -> duplicate suspect; entity without claims
    ingest_claim(c, ClaimCandidate(subject=EntityRef(label="정규장", class_id="Market"), prop_id="description", value_text="09:00 시장", evidence=ev("D01:p001:001", "09:00부터")))
    c.execute("INSERT INTO entity(entity_id,label,class_id) VALUES('Market:빈','빈','Market')")
    build_semantic_views(c)
    c.close()


def test_build_rdb_json(tmp_path):
    db = tmp_path / "a.db"
    make_db(db)
    p = build(tmp_path / "out" / "compare", {"v1": db, "v2": db, "missing": tmp_path / "none.db"})
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["schema_version"] == 1 and "error" in d["systems"]["missing"]
    s = d["systems"]["v1"]
    assert s["claim_status"]["CONFLICT"] == 2 and s["routes"]["CONFLICT"] == 1 and set(s["routes"]) >= {"NEW", "SUPERSEDE"}
    assert s["rejections"]["by_reason"] == {"FAIL_VALUE_NOT_IN_QUOTE": 1} and s["rejections"]["total"] == 1
    assert s["provenance"]["verified_rate"] == 1.0
    assert s["entities"]["zero_claim"] == 1 and sum(h["n"] for h in s["entities"]["histogram"]) == s["entities"]["total"]
    assert s["duplicate_suspects"]["count"] == 1 and s["duplicate_suspects"]["examples"][0]["norm_label"] == "정규장"
    c = s["conflicts"]
    assert c["queue_total"] == 1 and c["examples"][0]["existing"]["value"] == "09:00" and c["examples"][0]["incoming"]["value"] == "15:30"
    assert c["examples"][0]["incoming"]["doc_id"] == "D08" and c["examples"][0]["existing"]["page"] == 1
    assert {v["name"] for v in s["views"]} >= {"v_fact", "v_conflict", "v_provenance"}
    assert {x["doc_id"] for x in s["claims_per_doc"]} == {"D01", "D08"}


def test_readonly(tmp_path):
    db = tmp_path / "a.db"
    make_db(db)
    before = db.read_bytes()
    build(tmp_path / "o" / "compare", {"v1": db})
    assert db.read_bytes() == before
