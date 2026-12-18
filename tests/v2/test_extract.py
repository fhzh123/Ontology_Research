"""v2 extractor / canonical / packs / cards (domain-neutral, HR-regulation fixtures). Owner: Engineer_1."""
import json
import pathlib
import re
import sqlite3

import pytest

from kms.models import ClaimCandidate, EntityRef, Evidence, ExtractionResult, OntoClass, OntoProperty, TBox
from kms.v2 import cards
from kms.v2.canonical import canonicalize, surface_key
from kms.v2.extractor import _system_prompt
from kms.v2.packs import get_pack

ROOT = pathlib.Path(__file__).resolve().parents[2]
V2 = ROOT / "kms" / "v2"


def _db():
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "kms" / "schema.sql").read_text())
    conn.execute("INSERT INTO onto_class(class_id,label_ko) VALUES ('Policy','제도'),('Agent','주체'),('Quantity','수량')")
    conn.execute("INSERT INTO onto_property(prop_id,label_ko,kind,domain,range) VALUES "
                 "('grantsDays','부여일수','datatype','Policy','xsd:integer'),('appliesTo','적용대상','object','Policy','Agent'),('description','설명','datatype',NULL,'xsd:string')")
    return conn


def _res(*labels, cls="Policy", chunk="H01:p001:001"):
    cl = [ClaimCandidate(subject=EntityRef(label=l, class_id=cls), prop_id="description", value_text="x",
                         evidence=Evidence(chunk_id=chunk, quote="x")) for l in labels]
    return [ExtractionResult(claims=cl)]


def _entities(conn):
    return {r[0] for r in conn.execute("SELECT label FROM entity")}


def test_no_domain_hardcoding_in_v2_sources():
    for f in (V2 / "extractor.py", V2 / "canonical.py"):
        t = f.read_text()
        assert not re.search(r"증권|KRX|NXT|넥스트|영웅문|\bD0\d\b", t), f.name


def test_prompt_uses_domain_hint():
    t = TBox(classes=[], properties=[])
    assert "증권" not in _system_prompt(t)
    object.__setattr__(t, "domain_hint", "인사 규정") if hasattr(t, "domain_hint") else None
    if hasattr(t, "domain_hint"):
        assert "인사 규정" in _system_prompt(t)


def test_generic_normalisation_merges_spacing_brackets_case():
    conn = _db()
    out = canonicalize(_res("연차 휴가", "연차휴가", "연차 (유급)", "연차(유급)", "HR Portal", "hr portal", "ＨＲ Portal"), conn)
    refs = [c.subject for c in out[0].claims]
    assert refs[0].entity_id == refs[1].entity_id
    assert refs[2].entity_id == refs[3].entity_id
    assert refs[4].entity_id == refs[5].entity_id == refs[6].entity_id
    assert len(_entities(conn)) == 3


def test_default_has_no_domain_aliases_but_pack_does():
    assert surface_key("한국거래소")[1] != surface_key("KRX")[1]
    pack = get_pack("securities")
    assert surface_key("한국거래소", pack)[0] == "KRX"
    conn = _db()
    conn.execute("INSERT INTO onto_class(class_id,label_ko) VALUES ('Exchange','거래소')")
    out = canonicalize(_res("한국거래소", "KRX", cls="Exchange"), conn, pack="securities")
    assert out[0].claims[0].subject.entity_id == out[0].claims[1].subject.entity_id == "Exchange:krx"
    conn2 = _db()
    conn2.execute("INSERT INTO onto_class(class_id,label_ko) VALUES ('Exchange','거래소')")
    out2 = canonicalize(_res("한국거래소", "KRX", cls="Exchange"), conn2)
    assert out2[0].claims[0].subject.entity_id != out2[0].claims[1].subject.entity_id


def test_unknown_pack_raises_and_env_pack(monkeypatch):
    with pytest.raises(ValueError):
        get_pack("nope")
    assert get_pack(None) is None
    monkeypatch.setenv("KMS_PACK", "securities")
    assert get_pack(None).name == "securities"


def test_substitution_variants_never_merge():
    conn = _db()
    out = canonicalize(_res("정규직 휴가", "계약직 휴가", "휴직 신청서", "휴직 신청서류"), conn)
    ids = [c.subject.entity_id for c in out[0].claims]
    assert ids[0] != ids[1]
    assert ids[2] != ids[3]          # near-match → unresolved_alias, not merged
    assert conn.execute("SELECT count(*) FROM unresolved_alias").fetchone()[0] >= 1


def _cards_db(n_big=15):
    conn = _db()
    conn.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,sha256,page_count) VALUES ('H01','t','f','p','규정','s',1)")
    conn.execute("INSERT INTO chunk VALUES ('H01:p001:001','H01',1,1,'paragraph','[]','x',0,1,'text')")
    for eid, lab in [("Policy:annual", "연차휴가"), ("Policy:empty", "빈제도"), ("Agent:staff", "직원")]:
        conn.execute("INSERT INTO entity(entity_id,label,class_id) VALUES (?,?,?)", (eid, lab, eid.split(":")[0]))
    conn.execute("INSERT INTO entity_alias VALUES ('연차','Policy:annual')")

    def add(i, subj, prop, **kw):
        conn.execute("INSERT INTO claim(claim_id,subject_id,prop_id,object_id,value_text,value_num,unit,scope,condition_text,status,route) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,'NEW')",
                     (f"C{i:03d}", subj, prop, kw.get("obj"), kw.get("vt"), kw.get("vn"), kw.get("unit"), kw.get("scope", ""),
                      kw.get("cond"), kw.get("status", "ACTIVE")))
        conn.execute("INSERT INTO claim_provenance VALUES (?,?,?,?,?,0,1,1,'rule')", (f"C{i:03d}", "H01:p001:001", "H01", "PRIMARY", "근속 1년 이상 연차 15일"))
    add(0, "Policy:annual", "grantsDays", vt="15", vn=15, unit="일", scope="근속 1년 이상", cond="단, 수습 제외")
    add(1, "Policy:annual", "appliesTo", obj="Agent:staff")
    add(2, "Policy:annual", "grantsDays", vt="16", vn=16, unit="일", scope="근속 3년 이상", status="CONFLICT")
    add(3, "Policy:annual", "grantsDays", vt="99", status="SUPERSEDED")
    for i in range(4, 4 + n_big):
        add(i, "Policy:annual", "description", vt=f"설명{i}")
    return conn


def test_cards_split_and_filter_and_version():
    conn = _cards_db()
    v0 = cards.cards_version(conn)
    n = cards.build_cards(conn)
    assert n >= 4
    assert not conn.execute("SELECT 1 FROM entity_card WHERE entity_id='Policy:empty'").fetchone()   # 0-claim entity: no card
    subs = {r[0] for r in conn.execute("SELECT sub_key FROM entity_card WHERE entity_id='Policy:annual'")}
    assert {"_head", "grantsDays", "appliesTo", "description"} <= subs                                  # split per property
    got = cards.get_cards(conn, ["Policy:annual"], prop_ids=["grantsDays"])
    texts = "\n".join(g["text"] for g in got)
    assert "근속 1년 이상" in texts and "조건: 단, 수습 제외" in texts and "⚠충돌" in texts
    assert "15일" in texts and "H01 p1" in texts and "99" not in texts                                 # superseded excluded
    assert "설명4" not in texts and "직원" not in texts                                                   # other sub-cards filtered out
    assert "연차" in got[0]["text"]                                                                      # head has alias
    assert cards.get_cards(conn, ["Policy:annual"], max_chars=10)[0]["sub_key"] == "_head"
    conn.execute("UPDATE claim SET status='SUPERSEDED' WHERE claim_id='C000'")
    assert cards.cards_version(conn) != v0


def test_incremental_rebuild_only_touches_dirty_entity():
    conn = _cards_db(n_big=0)
    cards.build_cards(conn)
    conn.execute("UPDATE claim SET value_text='20', value_num=20 WHERE claim_id='C000'")
    cards.build_cards(conn, ["Policy:annual"])
    t = "\n".join(g["text"] for g in cards.get_cards(conn, ["Policy:annual"]))
    assert "(근속 1년 이상): 20일" in t and "(근속 1년 이상): 15일" not in t
    assert cards.build_cards(conn, []) == 0


# ── object property carrying a literal (FAIL_SCHEMA sample from out/v2 build) ──
def _snapshot_db():
    snap = json.loads((pathlib.Path(__file__).parent / "fixtures" / "tbox_snapshot.json").read_text())
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "kms" / "schema.sql").read_text())
    for cid, lab, par in snap["classes"]:
        conn.execute("INSERT INTO onto_class(class_id,label_ko) VALUES (?,?)", (cid, lab))
    for cid, lab, par in snap["classes"]:
        conn.execute("UPDATE onto_class SET parent_id=? WHERE class_id=?", (par, cid))
    for pid, lab, kind, dom, rng in snap["props"]:
        conn.execute("INSERT INTO onto_property(prop_id,label_ko,kind,domain,range) VALUES (?,?,?,?,?)", (pid, lab, kind, dom, rng))
    return conn


def _rejected():
    rows = json.loads((pathlib.Path(__file__).parent / "fixtures" / "fail_schema.json").read_text())
    return [ExtractionResult(claims=[ClaimCandidate.model_validate(r)]) for r in rows]


def test_split_object_literal_claims():
    conn = _snapshot_db()
    results = _rejected()
    before = {i: r.claims[0].model_copy(deep=True) for i, r in enumerate(results)}
    canonicalize(results, conn)
    for i, r in enumerate(results):
        orig = before[i]
        if orig.prop_id not in ("hasQuantity", "hasSchedule"):
            assert len(r.claims) == 1 and r.claims[0].value_text == orig.value_text    # other object props untouched
            continue
        obj_claim, *data = r.claims
        assert obj_claim.prop_id == orig.prop_id and obj_claim.object is not None
        assert obj_claim.value_text is None and obj_claim.value_num is None and obj_claim.unit is None
        assert obj_claim.scope == orig.scope
        assert data, "literal must move to a data claim"
        for d in data:
            assert d.object is None and d.subject.entity_id == obj_claim.object.entity_id
            assert d.evidence == orig.evidence                                               # evidence copied unchanged
            assert d.prop_id in ("value", "unit", "startTime", "endTime", "duration")
        props = {d.prop_id: d for d in data}
        if orig.prop_id == "hasQuantity" and orig.value_num is not None:
            assert props["value"].value_num == orig.value_num and props["value"].unit == orig.unit
        if orig.prop_id == "hasSchedule" and "~" in (orig.value_text or ""):
            a, b = orig.value_text.split("~")
            assert props["startTime"].value_text == a and props["endTime"].value_text == b
    # minted entities are real rows, so the gatekeeper's object/subject FK holds
    assert conn.execute("SELECT count(*) FROM entity WHERE class_id IN ('Schedule','Quantity','LimitAmount','FeeRate')").fetchone()[0] >= 4


def test_split_clock_time_and_duration():
    conn = _snapshot_db()
    ev = Evidence(chunk_id="D01:p001:001", quote="① 신청 후 3일 이내")
    mk = lambda **kw: ExtractionResult(claims=[ClaimCandidate(subject=EntityRef(label="신청", class_id="Concept"), prop_id="hasSchedule",
                                                              evidence=ev, **kw)])
    r1 = mk(object=EntityRef(label="신청기한", class_id="Schedule"), value_text="3일", value_num=3, unit="일")
    canonicalize([r1], conn)
    d = {c.prop_id: c for c in r1.claims}
    assert d["duration"].value_text == "3일" and d["duration"].subject.label == "신청기한"
    assert r1.claims[0].value_text is None
