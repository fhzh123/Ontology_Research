import json
import sqlite3

import pytest

from kms.eval_v2.attribute import attribute
from kms.eval_v2.judge import Chunks, answer_state, judge_record, judge_run, match_nugget, extract_times

CH = {"D02:p003:004": "정규장 08:00 ~ 08:50 프리마켓 거래수수료는 0.015% 이다. 25.03.04 오픈.",
      "D02:p001:001": "관련 없는 이웃 문장이다.",
      "D03:p001:001": "신용융자 이자율 연 9.7%는 다른 상품이다."}
chunks = Chunks(CH.get)


class FakeLLM:
    def __init__(self, verdict="support", reason="ok"):
        self.verdict, self.reason, self.calls = verdict, reason, 0

    def complete_json(self, system, user, model, max_tokens=0):
        self.calls += 1
        import re
        nids = re.findall(r"nid=(\w+)", user)
        return model(verdicts=[{"nid": n, "verdict": self.verdict, "reason": self.reason} for n in nids] or
                     [{"nid": "assert", "verdict": self.verdict, "reason": self.reason}])


def rec(archetype="A1", state="ANSWERABLE", nuggets=None, spans=None):
    return {"qid": "Q1", "archetype": archetype, "question": "프리마켓 수수료는?", "expected_state": state,
            "nuggets": nuggets if nuggets is not None else [{"nid": "n1", "kind": "value", "value": "0.015", "unit": "%", "vital": True, "span_ids": ["s1"]}],
            "spans": spans if spans is not None else [{"sid": "s1", "chunk_id": "D02:p003:004", "doc_id": "D02", "page": 3, "start": 0, "end": 5, "text": "x"}]}


def run(answer, cites=("D02:p003:004",), status="OK", **kw):
    return {"qid": "Q1", "system": "v2", "regime": "offline", "answer": answer, "status": status,
            "citations": [{"chunk_id": c, "doc_id": "D02", "page": 3, "quote": ""} for c in cites], **kw}


def test_normalisation():
    assert match_nugget({"kind": "value", "value": "0.015", "unit": "%"}, "(KRX) 0.015%") == "support"
    assert match_nugget({"kind": "value", "value": "0.015", "unit": "%"}, "KRX 0.015 %") == "support"
    assert match_nugget({"kind": "value", "value": "50000", "unit": "원"}, "5만원") == "support"
    assert match_nugget({"kind": "value", "value": "0.015", "unit": "%"}, "0.15%") is None
    assert match_nugget({"kind": "date", "value": "25.03.04"}, "2025년 3월 4일 오픈") == "support"
    assert match_nugget({"kind": "time", "value": "08:00 ~ 08:50"}, "오전 8시부터 8시 50분까지") == "support"
    assert match_nugget({"kind": "time", "value": "08:00 ~ 08:50"}, "08:00 ~ 09:00") is None
    assert extract_times("오후 3시 30분")[0] == {15 * 60 + 30}
    assert match_nugget({"kind": "state", "value": "DISALLOWED"}, "매매할 수 없습니다") == "support"
    assert match_nugget({"kind": "state", "value": "매매불가"}, "매매가 가능합니다") == "contradict"
    assert match_nugget({"kind": "value", "value": "30", "unit": "%", "comparator": "le"}, "30% 이상") == "contradict"


def test_answer_state():
    assert answer_state("근거를 찾을 수 없습니다", "OK") == "UNKNOWN" and answer_state("x", "UNKNOWN") == "UNKNOWN"
    assert answer_state("문서마다 상이합니다", "OK") == "CONFLICT" and answer_state("불가능합니다", "OK") == "DISALLOWED"


def test_l1_pass_without_llm():
    llm = FakeLLM()
    j = judge_record(rec(), run("프리마켓 수수료는 0.015%입니다."), chunks, llm)
    assert j["pass"] is True and j["decided_at"] == "L1" and llm.calls == 0 and j["citation_entails"] is True and j["vital_recall"] == 1.0


def test_wrong_value_fails_via_l2():
    j = judge_record(rec(), run("수수료는 0.15%입니다."), chunks, FakeLLM("miss", "값이 다름"))
    assert j["pass"] is False and j["decided_at"] == "L2" and j["vital_recall"] == 0.0
    j = judge_record(rec(), run("수수료는 0.15%입니다."), chunks, None)
    assert j["pass"] is None and j["f1_flag"]


def test_partial_is_zero_and_empty_reason_ungraded():
    r = rec(nuggets=[{"nid": "n1", "kind": "text", "value": "프리마켓 수수료 면제", "vital": True, "span_ids": ["s1"]}])
    assert judge_record(r, run("일부 면제"), chunks, FakeLLM("partial", "조건 누락"))["vital_recall"] == 0.0
    j = judge_record(r, run("면제입니다"), chunks, FakeLLM("support", ""))
    assert j["pass"] is None and j["f1_flag"]


def test_l3_citation_not_page_based():
    # right value, cited chunk does not entail it -> fail at L3 (neighbour page)
    j = judge_record(rec(), run("0.015%입니다", cites=("D02:p001:001",)), chunks, FakeLLM("miss", "인용에 없음"))
    assert j["pass"] is False and j["citation_entails"] is False and j["decided_at"] == "L3"
    # a different chunk that states the value passes (CQ11-style)
    j = judge_record(rec(), run("0.015%입니다", cites=("D02:p003:004",)), chunks, FakeLLM())
    assert j["pass"] is True
    assert judge_record(rec(), run("0.015%입니다", cites=()), chunks, FakeLLM())["pass"] is False


def test_unknown_abstain():
    r = rec("A8", "UNKNOWN_ABSTAIN", nuggets=[], spans=[])
    ok = judge_record(r, run("문서에서 근거를 찾을 수 없습니다.", cites=()), chunks, None)
    assert ok["pass"] is True and ok["abstain_ok"] is True
    neighbour = judge_record(r, run("연 9.7%는 신용융자 이자율이 아니라 다른 상품의 값이며, 해당 질문의 근거는 찾을 수 없습니다."), chunks, None)
    assert neighbour["pass"] is True
    bad = judge_record(r, run("수수료는 0.5%입니다.", cites=()), chunks, None)
    assert bad["pass"] is False and bad["abstain_ok"] is False
    asserted = judge_record(r, run("근거를 찾을 수 없으나 보통 0.5% 입니다."), chunks, FakeLLM("support", "값을 단정"))
    assert asserted["pass"] is False


def test_conflict_and_lcwa():
    two = [{"nid": "n1", "kind": "value", "value": "0.015", "unit": "%", "vital": True, "span_ids": ["s1"]},
           {"nid": "n2", "kind": "value", "value": "0.02", "unit": "%", "vital": True, "span_ids": ["s1"]}]
    r = rec("A7", "CONFLICTING_SOURCES", nuggets=two)
    both_no_flag = judge_record(r, run("0.015%와 0.02%입니다.", cites=("D02:p003:004",)), chunks, FakeLLM())
    assert both_no_flag["pass"] is False and both_no_flag["vital_recall"] == 1.0 and not both_no_flag["state_ok"]
    flagged = judge_record(r, run("문서마다 0.015%와 0.02%로 상충합니다.", status="CONFLICT"), chunks, FakeLLM())
    assert flagged["pass"] is True
    lc = rec("A6", "LCWA_NEGATIVE", nuggets=[{"nid": "n1", "kind": "state", "value": "DISALLOWED", "vital": True, "span_ids": ["s1"]}])
    assert judge_record(lc, run("프리마켓에서는 주문할 수 없습니다."), chunks, FakeLLM())["state_pred"] == "DISALLOWED"
    assert judge_record(lc, run("근거를 찾을 수 없습니다."), chunks, FakeLLM())["pass"] is False


def test_timeout_and_empty():
    assert judge_record(rec(), run("x", timeout=True), chunks, None)["pass"] is False
    assert judge_record(rec(), run(""), chunks, None)["pass"] is False


def test_judge_run_and_attribute(tmp_path):
    ds = [rec()]
    ds[0]["qid"] = "Q1"
    d2 = {**rec(), "qid": "Q2"}
    d3 = {**rec(), "qid": "Q3"}
    d4 = {**rec(), "qid": "Q4"}
    d5 = {**rec(), "qid": "Q5"}
    (tmp_path / "dataset.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in ds + [d2, d3, d4, d5]), encoding="utf-8")
    corp = tmp_path / "raw_corpus.db"
    c = sqlite3.connect(corp)
    c.execute("CREATE TABLE chunk(chunk_id TEXT, text TEXT)")
    c.executemany("INSERT INTO chunk VALUES(?,?)", list(CH.items()))
    c.commit(); c.close()
    kms = tmp_path / "kms.db"
    k = sqlite3.connect(kms)
    k.executescript("""CREATE TABLE claim(claim_id TEXT, prop_id TEXT, value_text TEXT, value_num REAL, unit TEXT, scope TEXT, condition_text TEXT, object_id TEXT);
      CREATE TABLE entity(entity_id TEXT, label TEXT);
      CREATE TABLE claim_provenance(claim_id TEXT, chunk_id TEXT);
      INSERT INTO claim VALUES('C1','rate','0.015%',0.015,'%','',NULL,NULL);
      INSERT INTO claim_provenance VALUES('C1','D02:p003:004');""")
    k.commit(); k.close()
    runs = tmp_path / "runs"; runs.mkdir()
    base = lambda q, ans, **kw: {"qid": q, "system": "v2", "regime": "offline", "answer": ans, "status": "OK",
                                "citations": [{"chunk_id": "D02:p003:004", "doc_id": "D02", "page": 3, "quote": ""}], **kw}
    lines = [base("Q1", "0.015%"),
             base("Q2", "수수료는 0.15%", trace={"evidence_chunk_ids": ["D02:p003:004"], "evidence_claim_ids": ["C1"]}),  # F6
             base("Q3", "모르겠다 0.9%", trace={"evidence_chunk_ids": [], "evidence_claim_ids": []}),                    # F5
             base("Q4", "x", timeout=True),                                                                               # F0
             base("Q5", "수수료는 0.15%", trace={"evidence_chunk_ids": [], "evidence_claim_ids": []})]
    (runs / "v2_offline.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8")
    judged = tmp_path / "judged"
    out = judge_run(tmp_path / "dataset.jsonl", runs / "v2_offline.jsonl", judged / "v2_offline.jsonl", llm=FakeLLM("miss", "다름"))
    res = {json.loads(l)["qid"]: json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()}
    assert res["Q1"]["pass"] is True and res["Q2"]["pass"] is False
    att = attribute(tmp_path / "dataset.jsonl", judged, runs, {"v2": kms})
    causes = {json.loads(l)["qid"]: json.loads(l)["cause"] for l in att.read_text(encoding="utf-8").splitlines()}
    assert "Q1" not in causes and causes["Q4"] == "F0" and causes["Q2"] == "F6"
    assert causes["Q3"] == "F5" and causes["Q5"] == "F5"
