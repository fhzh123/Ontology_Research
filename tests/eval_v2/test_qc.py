import json
from hashlib import sha1, sha256
from types import SimpleNamespace

import pytest

from kms.eval_v2 import qc
from tests.eval_v2.test_firewall import _mini_kms


def example(i=1):
    return dict(qid=f"Q{i:04d}", archetype="A1", question="인사 지침상 명칭은?",
                scope=dict(subject="직원", predicate="명칭", as_of=None, conditions=[]),
                expected_state="ANSWERABLE", reference_answer="hello",
                nuggets=[dict(nid="n1", kind="text", value="hello", unit=None,
                              comparator=None, polarity="pos", vital=True, span_ids=["s1"])],
                spans=[dict(sid="s1", chunk_id="D01:p001:001", doc_id="D01", page=1,
                            start=0, end=5, text="hello", sha1=sha1(b"hello").hexdigest())],
                proof_groups=[["s1"]], neg_certificate=[],
                gen=dict(model="openai:gpt-5.1", anchor_type="text", anchor_chunk="D01:p001:001",
                         prompt_sha1="a"*40), tier=None, sni=None,
                qc=dict(g1=None, g2=None, g3=None, g4=None, g5="pending"))


def reading(value="hello"):
    return qc.Reading(state="ANSWERABLE", nuggets=[qc.Atom(kind="text", vital=True, value=value, polarity="pos")])


@pytest.fixture
def index(tmp_path):
    return qc.Index(_mini_kms(tmp_path / "fixture.db"))


def test_g1_is_blind_and_multiset_preserves_duplicates(index, monkeypatch):
    calls = []

    def ask(role, instruction, payload, model):
        assert qc.SPEC_KO in instruction
        assert "근거가 답을 뒷받침하면 답한다" in instruction
        assert payload["evidence"] == [{"section_path": [], "text": "<span>hello</span>"}]
        assert set(payload) == {"question", "evidence"}
        calls.append(role)
        return reading("hello" if role == "verifier_a" else "other")

    monkeypatch.setattr(qc, "_ask", ask)
    assert qc._evaluate(example(), index, {}) == "G1 mismatch"
    assert calls == ["verifier_a", "verifier_b"]
    r = example()
    r["nuggets"] *= 2
    assert not qc._same(r, reading())


def test_lcs_rewrite_once_and_retain_shortcut(index, monkeypatch):
    r = example()
    r["question"] = "hell"
    r["nuggets"][0]["value"] = "world"
    rewrites = []

    def ask(role, instruction, payload, model):
        if model is qc.Rewrite:
            rewrites.append(payload)
            return qc.Rewrite(question="hell?")
        return reading("world")

    monkeypatch.setattr(qc, "_ask", ask)
    log = {}
    assert qc._evaluate(r, index, log) is None
    assert len(rewrites) == 1 and log["lcs_after"] > 0.25
    assert log["shortcut"] and r["tier"] == 1 and r["sni"] == 0
    assert r["qc"]["g5"] == "pending"
    assert qc._lcs(example() | {"question": "hello"}) == 0


def test_ablations_are_separate_and_top1_only_demotes(index, monkeypatch):
    r = example()
    r.update(archetype="A3", question="hello")
    r["spans"].append(r["spans"][0] | dict(sid="s2", text="he", end=2,
                                            sha1=sha1(b"he").hexdigest()))
    calls = []

    def read(role, q, evidence):
        if role == "reader":
            calls.append(evidence)
        return reading()

    monkeypatch.setattr(qc, "_read", read)
    assert qc._evaluate(r, index, {}) is None
    assert calls[0] == calls[3] == ["hello"]
    # The shorter nested span cannot leak a second copy of the removed text.
    assert calls[1] == [{"section_path": [], "text": ""}]
    assert calls[2] == [{"section_path": [], "text": "<span>llo</span>"}]
    assert calls[4] == [{"section_path": [], "text": "<span>he</span><span>llo</span>"}]
    assert qc._tier(r, True, False, [False, False], False) == (2, 1)
    r["spans"][1]["page"] = 2
    assert qc._tier(r, True, False, [False, False], False) == (3, 1)
    assert qc._tier(r, True, False, [True, False], False) == (2, 0.5)
    assert qc._tier(r, True, False, [False, False], True)[0] == 1


@pytest.mark.parametrize("label,reason", [
    ("NEAR_MISS", None), ("LEAK", "LEAK"), ("IRRELEVANT", "no top-20 near miss")])
def test_unknown_is_audited_not_rejected_by_g1(index, monkeypatch, label, reason):
    r = example()
    r.update(archetype="A8", expected_state="UNKNOWN_ABSTAIN", nuggets=[], spans=[], proof_groups=[],
             neg_certificate=[dict(chunk_id="D01:p001:001", rank=1, score=1, label=None)])

    def ask(role, instruction, payload, model):
        if "chunks" in payload:
            return model(c1=label,
                            closed_and_outside=False)
        assert role == "reader"
        return qc.Reading(state="UNKNOWN_ABSTAIN", nuggets=[])

    monkeypatch.setattr(qc, "_ask", ask)
    log = {}
    assert qc._evaluate(r, index, log) == reason
    assert log["g1_deferred"]
    if not reason:
        assert r["tier"] == 1 and r["sni"] == 0


def test_negative_requires_explicit_closure(index, monkeypatch):
    r = example()
    r.update(archetype="A6", neg_certificate=[dict(chunk_id="D01:p001:001", rank=1)])
    monkeypatch.setattr(qc, "_ask", lambda *a: a[-1](c1="IRRELEVANT", closed_and_outside=False))
    assert qc._audit(r, index, {}) == "invalid closure"


@pytest.mark.parametrize("change", [dict(end=6), dict(page=2), dict(sha1="bad"), dict(text="HELLO")])
def test_invalid_span_precedes_llm(index, change):
    r = example()
    r["spans"][0].update(change)
    with pytest.raises(ValueError, match="span mismatch"):
        qc._evaluate(r, index, {})


def test_selection_keeps_rag_solvable_items_and_document_floors():
    index = SimpleNamespace(rows={}, docs={str(d): 21 for d in range(7)})
    rows = []
    for i in range(210):
        r = example(i)
        r["spans"][0]["doc_id"] = str(i % 7)
        r.update(tier=1, archetype=f"A{i%8+1}")
        rows.append(r)
    selected, counts = qc._select(rows, index)
    assert len(selected) == 100
    assert all(3 <= n <= 20 for n in counts["documents"].values())
    assert len(counts["archetypes"]) == 8


def test_files_and_manifest(tmp_path, monkeypatch):
    raw = _mini_kms(tmp_path / "fixture.db")
    source = tmp_path / "candidates.jsonl"
    source.write_text("".join(json.dumps(example(i))+"\n" for i in range(1, 18)))
    monkeypatch.setattr(qc, "_read", lambda *a: reading())
    manifest = qc.run_qc(raw, source, tmp_path)
    data = (tmp_path / "eval_dataset_v2.jsonl").read_bytes()
    assert manifest["selected"] == 17
    assert manifest["dataset_sha256"] == sha256(data).hexdigest()
    assert manifest["review_pending"] == 15
    assert len((tmp_path / "review_queue.jsonl").read_text().splitlines()) == 15
    assert all(json.loads(row)["qc"]["g5"] == "pending" for row in data.splitlines())


def test_review_queue_includes_disputes_and_boundaries():
    logs = [dict(qid=str(i), reason="G1 mismatch" if i < 20 else None,
                 lcs_after=0.24, shortcut=False) for i in range(40)]
    review = qc._review(logs)
    assert len(review) == len({r["qid"] for r in review}) == 15
    assert sum(r["reason"] is None for r in review) == 7


def test_near_miss_anywhere_in_top_twenty_certifies_unknown(monkeypatch):
    index = SimpleNamespace(rows={str(i): {"text": str(i)} for i in range(20)})
    cert = [dict(chunk_id=str(i), rank=i+1) for i in range(20)]
    r = example() | dict(archetype="A8", spans=[], nuggets=[], neg_certificate=cert)
    labels = ["IRRELEVANT"] * 20

    def classify(role, instruction, payload, model):
        return model(**dict(zip(payload["chunks"], labels)), closed_and_outside=False)

    monkeypatch.setattr(qc, "_ask", classify)
    assert qc._audit(r, index, {}) == "no top-20 near miss"
    labels[19] = "NEAR_MISS"
    assert qc._audit(r, index, {}) is None


def test_rare_type_can_displace_another_in_full_document():
    index = SimpleNamespace(rows={}, docs={str(d): 100 for d in range(6)})
    rows = []
    for d in index.docs:
        for arch in qc.ARCH_GOALS:
            if arch == "A7" and d != "0":
                continue
            for _ in range(15):
                r = example(len(rows))
                r["spans"][0]["doc_id"] = d
                r.update(archetype=arch, tier=2)
                rows.append(r)
    _, counts = qc._select(rows, index)
    assert counts["archetypes"] == qc.ARCH_GOALS
    assert max(counts["documents"].values()) <= 20
    assert counts["below_minimum"] == []


def test_equivalent_unit_formats_do_not_hide_unit_mismatches():
    n = dict(value="0.01450", unit="%", comparator="eq", polarity="pos")
    assert qc._atom(n) == qc._atom(n | dict(value="0.0145%", unit=None))
    assert qc._atom(n) != qc._atom(n | dict(value="0.0145", unit=None))
    assert qc._atom(n) != qc._atom(n | dict(polarity="neg"))


def test_equivalent_range_requires_both_bounds_and_preserves_polarity():
    gold = [dict(value="60", unit="%(하한 비율)", comparator="ge", polarity="pos"),
            dict(value="400", unit="%(상한 비율)", comparator="le", polarity="pos")]
    interval = dict(value="60% ~ 400%", unit=None, comparator="range", polarity="pos")
    gold = [dict(n, kind="value") for n in gold]
    interval["kind"] = "value"
    assert qc._matches(gold, [interval])
    assert not qc._matches(gold, [interval | dict(value="60~400")])
    assert not qc._matches(gold, [interval | dict(value="60%~401%")])
    assert not qc._matches(gold, [interval | dict(polarity="neg")])


def test_g1_shared_match_ignores_background_but_keeps_distinct_facts():
    base = dict(kind="time", value="20:10", vital=True, comparator="ge", polarity="pos")
    alt = base | dict(value="20시10분이후")
    extra = dict(kind="text", value="배경", vital=False, polarity="pos")
    assert qc._matches([base], [alt, extra])
    assert qc._matches([alt, extra], [base])
    assert not qc._matches([base], [alt | dict(value="20:11")])
    assert not qc._matches([base], [alt | dict(comparator="le")])
    assert not qc._matches([base], [alt | dict(polarity="neg")])
    amount = dict(kind="value", value="10", unit="일", polarity="pos")
    assert not qc._matches([amount], [amount | dict(unit="개월")])
    assert not qc._matches([amount], [amount | dict(vital=False)])


def test_verifier_disagreement_is_diagnostic_only(index, monkeypatch):
    # Both derived phrases contain the candidate, but not one another.
    r = example()
    r["nuggets"][0]["value"] = "탭"
    answers = iter([reading("인사 탭"), reading("관리 탭")])
    monkeypatch.setattr(qc, "_read", lambda role, *args: reading() if role == "reader" else next(answers))
    log = {}
    assert qc._evaluate(r, index, log) is None
    assert log["roundtrip"] == [True, True]
    assert not log["verifiers_agree"]


def test_reversed_procedure_fails():
    first = dict(kind="step", value="신청", polarity="pos")
    last = dict(kind="step", value="승인", polarity="pos")
    assert not qc._matches([first, last], [last, first], ordered=True)


def test_cross_kind_numeric_similarity_does_not_change_fact():
    amount = dict(kind="value", value="20", unit="초", polarity="pos")
    assert qc._matches([amount], [dict(kind="text", value="20초", polarity="pos")])
    assert not qc._matches([amount], [dict(kind="text", value="20분", polarity="pos")])
    assert not qc._matches([amount], [dict(kind="time", value="20:15", polarity="pos")])
    rule = dict(kind="entity", value="휴가 규정 제1조", polarity="pos")
    assert not qc._matches([rule], [rule | dict(value="휴가 규정 제11조")])


def test_omitted_comparator_is_not_an_explicit_equality():
    lower = dict(kind="value", value="60", unit="%", comparator="ge", polarity="pos")
    upper = dict(lower, value="400", comparator="le")
    assert qc._matches([lower, upper], [dict(lower, comparator=None), dict(upper, comparator=None)])
    assert qc._matches([lower], [dict(lower, comparator=None)])
    assert qc._matches([dict(lower, comparator=None)], [lower])
    assert not qc._matches([lower], [dict(lower, comparator="eq")])
    assert not qc._matches([lower], [dict(lower, comparator="le")])


def test_context_preserves_titles_surroundings_and_duplicate_text():
    index = SimpleNamespace(rows={
        "a": dict(section_path='["취업규칙","연차"]', text="일반 7일, 특별 7일. 끝"),
        "b": dict(section_path='["부록"]', text="추가 1일"),
    })
    spans = [dict(chunk_id="a", sid="s1", start=10, end=12),
             dict(chunk_id="a", sid="s2", start=0, end=2),
             dict(chunk_id="b", sid="s3", start=3, end=5)]
    full = qc._context(spans, index)
    assert full == [
        dict(section_path=["취업규칙", "연차"], text="<span>일반</span> 7일, 특별 <span>7일</span>. 끝"),
        dict(section_path=["부록"], text="추가 <span>1일</span>"),
    ]
    cut = qc._context(spans, index, "s1")
    assert cut[0]["text"] == "<span>일반</span> 7일, 특별 . 끝"
    assert cut[0]["section_path"] == full[0]["section_path"]
    assert cut[1] == full[1]


def test_leak_vs_near_miss_has_priority_without_qid_special_case(index, monkeypatch):
    r = example() | dict(archetype="A8", spans=[], nuggets=[], neg_certificate=[
        dict(chunk_id="D01:p001:001", rank=1)])
    monkeypatch.setattr(qc, "_ask", lambda role, instruction, payload, model: model(
        c1="LEAK" if role == "verifier_a" else "NEAR_MISS", closed_and_outside=False))
    log = {"qid": "Q9999"}
    assert qc._audit(r, index, log) is None
    assert log["leak_split"] and r["qc"]["leak_split"]
    assert r["neg_certificate"][0]["label"] == "NEAR_MISS"
    assert log["review_priority"] == "high"
    assert qc._review([dict(qid=str(i), reason="G1 mismatch") for i in range(20)] + [log])[0] == log


def test_time_interval_implies_range_and_preserves_explicit_conflicts():
    t = dict(kind="time", value="08:30-18:00", comparator=None, polarity="pos")
    assert qc._canonical([t])[0]["comparator"] == "range"
    assert qc._matches([t], [dict(t, comparator="range")])
    assert not qc._matches([t], [dict(t, comparator="ge")])
    assert not qc._matches([t], [dict(t, value="08:30-18:01")])
    assert not qc._matches([t], [dict(t, polarity="neg")])


def test_null_comparator_preserves_normalized_value_unit_and_polarity():
    n = dict(kind="value", value="1,000", unit="원", comparator=None, polarity="pos")
    bound = dict(n, value="1000.00", comparator="le")
    assert qc._matches([n], [bound])
    for change in [dict(value="999"), dict(unit="달러"), dict(polarity="neg")]:
        assert not qc._matches([n], [bound | change])
    state = dict(kind="state", value="DISALLOWED", comparator=None, polarity="neg")
    assert not qc._matches([state], [state | dict(polarity="pos")])


@pytest.mark.parametrize("state", ["LCWA_NEGATIVE", "CONFLICTING_SOURCES", "PARTIAL_CONSTRAINT_VIOLATION"])
def test_g1_compatible_state_requires_two_independent_coverings(state):
    r = example() | dict(expected_state=state)
    exact = reading().model_copy(update={"state": state})
    extra = reading()
    extra.nuggets.insert(0, reading("background").nuggets[0])
    log = {}
    assert qc._g1(r, [exact, extra], log)
    assert not log["verifiers_agree"]
    assert log["state_relaxed"] and r["qc"]["state_relaxed"]
    assert log["review_priority"] == "high"
    assert not qc._same(r, extra)  # reader scoring stays strict
    missing = {}
    assert not qc._g1(example() | dict(expected_state=state), [exact, reading("other")], missing)
    assert not missing["state_relaxed"]


@pytest.mark.parametrize("state", ["UNKNOWN_ABSTAIN", "LCWA_NEGATIVE", "CONFLICTING_SOURCES",
                                   "PARTIAL_CONSTRAINT_VIOLATION"])
def test_g1_rejects_reverse_state_change_even_with_correct_nuggets(state):
    result = reading().model_copy(update={"state": state})
    assert not qc._g1(example(), [reading(), result], {})


def test_g1_extra_answers_allowed_but_no_reusing_one_atom():
    r = example()
    extra = reading()
    extra.nuggets.extend(reading("extra").nuggets)
    assert qc._g1(r, [extra, reading()], {})
    r["nuggets"] *= 2
    assert not qc._g1(r, [extra, reading()], {})


@pytest.mark.parametrize("arch,votes,expected", [
    ("A8", (["LEAK", "IRRELEVANT"], ["IRRELEVANT", "LEAK"]), "LEAK"),
    ("A8", (["IRRELEVANT", "IRRELEVANT"], ["LEAK", "IRRELEVANT"]), None),
    ("A6", (["NEAR_MISS", "IRRELEVANT"], ["LEAK", "IRRELEVANT"]), "LEAK"),
])
def test_leak_votes_apply_to_the_entire_question(arch, votes, expected, monkeypatch):
    index = SimpleNamespace(rows={c: dict(text=c) for c in ("x", "y")})
    r = example() | dict(archetype=arch, neg_certificate=[
        dict(chunk_id="x", rank=1), dict(chunk_id="y", rank=2)])

    def ask(role, instruction, payload, model):
        labels = votes[qc.VERIFIERS.index(role)]
        return model(c1=labels[0], c2=labels[1], closed_and_outside=True)

    monkeypatch.setattr(qc, "_ask", ask)
    log = {}
    assert qc._audit(r, index, log) == expected
    assert tuple(a["labels"] for a in log["audits"]) == votes
    assert log["leak_split"] == (expected is None)
    if expected is None:
        assert r["qc"]["leak_split"]
        assert r["neg_certificate"][0]["label"] == "NEAR_MISS"


def test_selection_caps_a1_even_when_other_types_are_unavailable():
    index = SimpleNamespace(rows={}, docs={str(d): 100 for d in range(6)})
    rows = []
    for i in range(140):
        r = example(i)
        r["spans"][0]["doc_id"] = str(i % 6)
        r.update(tier=1, archetype="A1" if i < 120 else "A3")
        rows.append(r)
    selected, counts = qc._select(rows, index)
    assert len(selected) == 44
    assert counts["archetypes"] == {"A1": 24, "A3": 20}
    assert counts["archetype_shortfalls"] == dict(qc.ARCH_GOALS, A1=0, A3=0)


def test_g5_fills_from_both_high_priority_categories_before_ordinary_cases():
    logs = [dict(qid=str(i), reason="G1 mismatch") for i in range(20)]
    logs.extend(dict(qid=f"s{i}", state_relaxed=True, review_priority="high") for i in range(14))
    logs.append(dict(qid="split", label_disagreement=True, leak_split=True, review_priority="high"))
    assert {x["qid"] for x in qc._review(logs)} == {x["qid"] for x in logs[-15:]}


def test_conflict_consensus_corrects_state_before_reader_and_manifest(tmp_path, monkeypatch):
    r = example() | dict(archetype="A7", expected_state="CONFLICTING_SOURCES")
    r["spans"].append(r["spans"][0] | dict(sid="s2", text="he", end=2,
                                           sha1=sha1(b"he").hexdigest()))
    r["proof_groups"] = [["s1", "s2"]]
    raw = _mini_kms(tmp_path / "fixture.db")
    source = tmp_path / "candidates.jsonl"
    source.write_text(json.dumps(r) + "\n")
    monkeypatch.setattr(qc, "_read", lambda *args: reading())
    manifest = qc.run_qc(raw, source, tmp_path)
    item = json.loads((tmp_path / "eval_dataset_v2.jsonl").read_text())
    assert item["archetype"] == "A7" and item["expected_state"] == "ANSWERABLE"
    assert item["qc"]["state_adjudicated"] == "verifier_consensus"
    assert item["qc"]["false_conflict_probe"] is True
    assert not item["qc"].get("state_relaxed")
    assert item["tier"] == 1
    assert manifest["a7_true_conflicts"] == manifest["a7_unresolved"] == 0
    assert manifest["a7_false_conflict_probes"] == 1
    log = json.loads((tmp_path / "qc_log.jsonl").read_text())
    assert log["original_expected_state"] == "CONFLICTING_SOURCES"


def test_conflict_requires_two_covering_answerable_verifiers_for_adjudication():
    conflict = reading().model_copy(update={"state": "CONFLICTING_SOURCES"})
    for answers, passed, relaxed in [
        ([conflict, conflict], True, False),
        ([reading(), conflict], True, True),
        ([reading(), reading("other")], False, False),
    ]:
        r = example() | dict(archetype="A7", expected_state="CONFLICTING_SOURCES")
        log = {}
        assert qc._g1(r, answers, log) == passed
        assert r["expected_state"] == "CONFLICTING_SOURCES"
        assert log["state_relaxed"] == relaxed
        assert "false_conflict_probe" not in r["qc"]
