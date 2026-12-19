"""Tier-A structural gate: synthetic DB, contract shape, read-only open. LLM 0."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from kms.eval_v2.quality_v2 import build, measure_db, open_ro

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = (ROOT / "kms" / "schema.sql").read_text(encoding="utf-8")

REQUIRED = (
    "cr_true", "ontoclean_violations", "lir_star", "avr", "gts", "root_domain_share",
    "u_prop_given_class", "description_dump_rate", "alias_resolution_rate", "orphan_rate",
    "cross_doc_entity_rate", "cross_doc_jaccard", "lcwa_wiring", "tsc_typed",
    "citation_overrun", "unmodeled_condition_rate",
)


def _mini_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executescript("""
    INSERT INTO onto_class(class_id,label_ko,parent_id,definition,rigidity,origin) VALUES
      ('Concept','루트',NULL,'root','rigid','seed'),
      ('Agent','주체','Concept','agent','rigid','seed'),
      ('CustomerType','고객유형','Agent','category','non-rigid','induced'),
      ('Channel','채널','Concept','role','anti-rigid','seed'),
      ('Procedure','절차','Concept','proc','rigid','seed'),
      ('AccountOpeningProcedure','계좌개설','Procedure','leaf proc','rigid','induced'),
      ('Quantity','수량','Concept','qty','rigid','seed'),
      ('Schedule','일정','Concept','sch','rigid','seed'),
      ('Object','대상','Concept','obj','rigid','seed');
    INSERT INTO onto_property(prop_id,label_ko,kind,domain,range,functional,definition,origin) VALUES
      ('description','설명','datatype','Concept','xsd:string',0,'blob','seed'),
      ('hasSchedule','일정','object','Concept','Schedule',0,'sched','seed'),
      ('startTime','시작','datatype','Schedule','xsd:time',1,'t','seed'),
      ('value','값','datatype','Quantity','xsd:decimal',1,'v','seed'),
      ('isAllowed','허용','datatype','Concept','xsd:boolean',0,'b','seed');
    INSERT INTO document(doc_id,title,filename,path,doc_type,topic,sha256,page_count) VALUES
      ('D01','edu','a.pdf','/a','교육자료','매매제도(KRX)','0',1),
      ('D08','man','b.pdf','/b','업무매뉴얼','매매제도(KRX,NXT)','0',1);
    INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,text,char_start,char_end) VALUES
      ('D01:p001:001','D01',1,1,'heading','제목',0,2),
      ('D01:p001:002','D01',1,2,'paragraph','정규장은 09:00에 시작한다.',10,40),
      ('D08:p001:001','D08',1,1,'paragraph','매뉴얼 본문 텍스트입니다.',100,140);
    INSERT INTO entity(entity_id,label,class_id) VALUES
      ('Agent:krx','KRX','Agent'),
      ('CustomerType:retail','개인고객','CustomerType'),
      ('Procedure:open','계좌개설절차','Procedure'),
      ('AccountOpeningProcedure:std','표준개설','AccountOpeningProcedure'),
      ('Schedule:reg','정규장','Schedule'),
      ('Quantity:fee','수수료','Quantity'),
      ('Object:orphan','고아','Object'),
      ('Channel:hts','HTS','Channel');
    INSERT INTO entity_alias(alias,entity_id) VALUES ('krx','Agent:krx'), ('정규장','Schedule:reg');
    INSERT INTO unresolved_alias(alias) VALUES ('미해소표면');
    INSERT INTO claim(claim_id,subject_id,prop_id,object_id,value_text,value_num,scope,has_unmodeled_condition,status,route) VALUES
      ('C1','Agent:krx','hasSchedule','Schedule:reg',NULL,NULL,'',0,'ACTIVE','NEW'),
      ('C2','Schedule:reg','startTime',NULL,'09:00',NULL,'',0,'ACTIVE','NEW'),
      ('C3','Schedule:reg','startTime',NULL,'26.01.31',NULL,'bad',0,'ACTIVE','NEW'),
      ('C4','Quantity:fee','value',NULL,'0.015',0.015,'',0,'ACTIVE','NEW'),
      ('C5','Agent:krx','description',NULL,'정규장 운영 설명 문장이 인용보다 길다',NULL,'',1,'ACTIVE','NEW'),
      ('C6','Agent:krx','isAllowed',NULL,'false',NULL,'',0,'ACTIVE','NEW'),
      ('C7','Procedure:open','description',NULL,'절차 설명',NULL,'',0,'ACTIVE','NEW'),
      ('C8','AccountOpeningProcedure:std','description',NULL,'표준',NULL,'',0,'ACTIVE','NEW');
    INSERT INTO claim_provenance(claim_id,chunk_id,doc_id,role,quote,span_start,span_end,verified) VALUES
      ('C1','D01:p001:002','D01','PRIMARY','정규장',10,13,1),
      ('C2','D01:p001:002','D01','PRIMARY','09:00',16,21,1),
      ('C3','D01:p001:002','D01','PRIMARY','09:00',16,21,1),
      ('C4','D01:p001:002','D01','PRIMARY','0.015',10,15,1),
      ('C5','D01:p001:002','D01','PRIMARY','정규장',10,13,1),
      ('C6','D08:p001:001','D08','PRIMARY','매뉴얼',100,103,1),
      ('C7','D01:p001:002','D01','PRIMARY','시작',22,24,1),
      ('C8','D08:p001:001','D08','PRIMARY','본문',104,106,1);
    INSERT INTO coverage_statement(owner_id,prop_id,scope,is_exhaustive,evidence_chunk_id,approved_by)
      VALUES ('Agent:krx','hasSchedule','',1,'D01:p001:002',NULL);
    """)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def mini(tmp_path):
    return _mini_db(tmp_path / "mini.db")


def test_open_ro_rejects_writes(mini):
    conn = open_ro(mini)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO unresolved_alias(alias) VALUES ('x')")
    conn.close()


def test_contract_shape_and_required_metrics(mini, tmp_path):
    out = tmp_path / "gate_tierA.json"
    path = build({"v2": mini}, out)
    assert path == out
    data = json.loads(out.read_text(encoding="utf-8"))
    recs = data["systems"]["v2"]
    for name in REQUIRED:
        assert name in recs, name
        row = recs[name]
        assert set(row) >= {"value", "threshold", "pass", "definition"}
        assert isinstance(row["definition"], str) and row["definition"]
        assert isinstance(row["pass"], bool)


def test_cr_true_flags_bad_time_but_accepts_boolean(mini):
    m = measure_db(mini)
    # datatype claims: C2 ok, C3 bad time, C4 ok, C5 description ok, C6 boolean 'false' ok, C7, C8
    assert m["cr_true"]["detail"]["lexically_invalid"] == 1
    assert m["cr_true"]["value"] < 1.0
    assert m["cr_true"]["pass"] is False


def test_ontoclean_identity_customer_type(mini):
    m = measure_db(mini)
    items = m["ontoclean_violations"]["detail"]["items"]
    assert any("CustomerType" in x and "identity" in x for x in items)
    assert m["ontoclean_violations"]["pass"] is False


def test_lir_star_excludes_reified_schedule(mini):
    m = measure_db(mini)
    d = m["lir_star"]["detail"]
    assert d["definition_id"] == "R1_structural_reification_primary"
    # Schedule:reg is object of hasSchedule and has only datatype claims → reified
    assert d["reified_structural"] >= 1
    assert 0.0 <= m["lir_star"]["value"] <= 1.0
    assert "구조적 재화" in m["lir_star"]["definition"]


def test_avr_counts_abstract_policy_direct_instances(mini):
    m = measure_db(mini)
    # Procedure and Object and Channel are non-leaf? Channel has no children so leaf.
    # Object is non-leaf? Object has no children in fixture → leaf, AVR 0 from Object.
    # Procedure is non-leaf (AccountOpeningProcedure) and is NOT in ABSTRACT_POLICY.
    # Agent is non-leaf? CustomerType child → Agent in ABSTRACT, Agent:krx is direct on Agent.
    assert m["avr"]["detail"]["abstract_direct"] >= 1
    assert m["avr"]["pass"] is False


def test_gts_and_description_dump(mini):
    m = measure_db(mini)
    assert m["description_dump_rate"]["detail"]["description_claims"] == 3
    assert m["gts"]["value"] == m["description_dump_rate"]["value"]
    assert m["gts"]["pass"] is False


def test_alias_orphan_overrun_unmodeled(mini):
    m = measure_db(mini)
    assert m["alias_resolution_rate"]["detail"] == {"resolved": 2, "unresolved": 1}
    # Object:orphan, Channel:hts, CustomerType:retail have no claims
    assert m["orphan_rate"]["detail"]["orphans"] == 3
    assert m["citation_overrun"]["value"] >= 1  # C5 value longer than quote
    assert m["unmodeled_condition_rate"]["detail"]["unmodeled"] == 1


def test_lcwa_generated_unapproved_unread(mini):
    m = measure_db(mini)
    v = m["lcwa_wiring"]["value"]
    assert v["generated"] == 1
    assert v["approved"] == 0
    assert v["read_path"] is False
    assert m["lcwa_wiring"]["pass"] is False


def test_cross_doc_jaccard_paired_manuals(mini):
    m = measure_db(mini)
    j = m["cross_doc_jaccard"]["value"]
    assert "D01↔D08" in j["paired"]
    assert m["cross_doc_entity_rate"]["value"] >= 0.0


def test_build_does_not_mutate_source(mini, tmp_path):
    before = mini.read_bytes()
    build({"sys": mini}, tmp_path / "out.json")
    assert mini.read_bytes() == before


def test_quality_v2_does_not_import_llm_or_systems():
    src = (ROOT / "kms" / "eval_v2" / "quality_v2.py").read_text(encoding="utf-8")
    for banned in ("kms.llm", "kms.v1", "kms.v2", "kms.ontology", "openai", "anthropic"):
        assert banned not in src
