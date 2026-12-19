"""Unit tests for kms.eval_v2.schema (JSON Schema 2020-12 contract & conditional rules)."""
from __future__ import annotations

import copy
import json

from kms.eval_v2.schema import ITEM_SCHEMA, validate, validate_jsonl


def _base_a1() -> dict:
    return {
        "qid": "Q0001",
        "archetype": "A1",
        "question": "프리마켓 운영 시각은 언제인가요?",
        "scope": {"subject": "프리마켓", "predicate": "운영 시각", "as_of": None, "conditions": ["NXT"]},
        "expected_state": "ANSWERABLE",
        "reference_answer": "프리마켓은 08:00 ~ 08:50에 운영됩니다.",
        "nuggets": [
            {
                "nid": "n1",
                "kind": "time",
                "value": "08:00 ~ 08:50",
                "unit": None,
                "comparator": "range",
                "polarity": "pos",
                "vital": True,
                "span_ids": ["s1"],
            }
        ],
        "spans": [
            {
                "sid": "s1",
                "chunk_id": "D02:p003:004",
                "doc_id": "D02",
                "page": 3,
                "start": 120,
                "end": 133,
                "text": "08:00 ~ 08:50",
                "sha1": "a1b2c3d4",
            }
        ],
        "proof_groups": [["s1"]],
        "neg_certificate": [],
        "gen": {
            "model": "openai:gpt-5.1",
            "anchor_type": "time",
            "anchor_chunk": "D02:p003:004",
            "prompt_sha1": "deadbeef",
        },
        "tier": None,
        "sni": None,
        "qc": {"g1": None, "g2": None, "g3": None, "g4": None, "g5": "pending"},
    }


def test_schema_metadata_is_draft_2020_12():
    assert ITEM_SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "allOf" in ITEM_SCHEMA
    assert set(ITEM_SCHEMA["required"]) == set(_base_a1().keys())


def test_valid_a1_pre_and_post_qc():
    rec = _base_a1()
    assert validate(rec) == []

    # Post-QC strict validation requires tier and sni
    assert any("tier" in e for e in validate(rec, strict_qc=True))
    rec["tier"] = 1
    rec["sni"] = 0.0
    rec["qc"] = {"g1": True, "g2": True, "g3": True, "g4": True, "g5": "pending"}
    assert validate(rec, strict_qc=True) == []


def test_a6_requires_closure_span_and_neg_certificate():
    rec = _base_a1()
    rec["archetype"] = "A6"
    rec["expected_state"] = "LCWA_NEGATIVE"
    rec["neg_certificate"] = []
    errs = validate(rec)
    assert any("A6 requires a non-empty neg_certificate" in e for e in errs)

    rec["neg_certificate"] = [{"chunk_id": "D06:p002:001", "rank": 1, "score": 9.1, "label": "NEAR_MISS"}]
    assert validate(rec) == []

    # Removing closure span fails A6
    no_span = copy.deepcopy(rec)
    no_span["spans"] = []
    no_span["nuggets"] = []
    no_span["proof_groups"] = []
    errs2 = validate(no_span)
    assert any("A6 requires at least one closure evidence span" in e for e in errs2)


def test_a7_requires_two_distinct_spans():
    rec = _base_a1()
    rec["archetype"] = "A7"
    rec["expected_state"] = "CONFLICTING_SOURCES"
    # Only 1 span -> invalid
    assert any("A7 requires at least 2 spans" in e for e in validate(rec))

    # 2 spans with identical text -> invalid
    dup_span = copy.deepcopy(rec["spans"][0])
    dup_span["sid"] = "s2"
    dup_span["chunk_id"] = "D08:p005:002"
    rec["spans"].append(dup_span)
    assert any("2 distinct texts/values" in e for e in validate(rec))

    # 2 spans with differing values -> valid
    rec["spans"][1]["text"] = "08:00 ~ 08:55"
    rec["spans"][1]["end"] = rec["spans"][1]["start"] + len("08:00 ~ 08:55")
    rec["proof_groups"] = [["s1", "s2"]]
    assert validate(rec) == []


def test_a8_empty_positive_evidence_and_near_miss():
    rec = _base_a1()
    rec["archetype"] = "A8"
    # Wrong expected_state + non-empty spans/nuggets + empty neg_certificate
    errs = validate(rec)
    assert any("UNKNOWN_ABSTAIN" in e for e in errs)
    assert any("nuggets to be empty" in e for e in errs)
    assert any("spans to be empty" in e for e in errs)

    rec["expected_state"] = "UNKNOWN_ABSTAIN"
    rec["nuggets"] = []
    rec["spans"] = []
    rec["proof_groups"] = []
    # Pre-QC candidate: label is None (G3 not run yet) -> allowed when strict_qc is not forced
    rec["neg_certificate"] = [{"chunk_id": "D03:p010:002", "rank": 1, "score": 11.4, "label": None}]
    assert validate(rec) == []
    assert any("NEAR_MISS" in e for e in validate(rec, strict_qc=True))

    # Post-G3 labeled only IRRELEVANT -> fails NEAR_MISS rule
    rec["neg_certificate"] = [{"chunk_id": "D03:p010:002", "rank": 1, "score": 11.4, "label": "IRRELEVANT"}]
    assert any("NEAR_MISS" in e for e in validate(rec))

    # Post-G3 with NEAR_MISS and LEAK -> fails LEAK rule
    rec["neg_certificate"].append({"chunk_id": "D03:p010:003", "rank": 2, "score": 10.2, "label": "NEAR_MISS"})
    rec["neg_certificate"].append({"chunk_id": "D03:p010:004", "rank": 3, "score": 9.8, "label": "LEAK"})
    assert any("LEAK" in e for e in validate(rec))

    # Clean NEAR_MISS + IRRELEVANT -> valid
    rec["neg_certificate"] = rec["neg_certificate"][:2]
    assert validate(rec) == []


def test_cross_field_span_offset_and_reference_checks(tmp_path):
    rec = _base_a1()
    rec["spans"][0]["end"] = 125  # len("08:00 ~ 08:50") == 13 != 5
    rec["nuggets"][0]["span_ids"] = ["s999"]
    rec["proof_groups"] = [["s999"]]
    errs = validate(rec)
    assert any("length mismatch" in e for e in errs)
    assert any("unknown spans" in e for e in errs)

    p = tmp_path / "items.jsonl"
    good = _base_a1()
    p.write_text(json.dumps(good, ensure_ascii=False) + "\n" + json.dumps(rec, ensure_ascii=False) + "\n")
    failures = validate_jsonl(p)
    assert "Q0001" in failures  # duplicate qid + bad second record


def test_cli_corpus_and_unimplemented_fallbacks(tmp_path, monkeypatch, capsys):
    import sqlite3
    import types
    from kms.eval_v2 import cli

    src_db = tmp_path / "kms.db"
    c = sqlite3.connect(src_db)
    c.executescript(
        "CREATE TABLE document(doc_id TEXT PRIMARY KEY, title TEXT);"
        "CREATE TABLE chunk(chunk_id TEXT PRIMARY KEY, doc_id TEXT, page INT, text TEXT);"
        "INSERT INTO document VALUES('D01','문서1');"
        "INSERT INTO chunk VALUES('D01:p001:001','D01',1,'본문 텍스트');"
    )
    c.commit()
    c.close()

    out_dir = tmp_path / "eval2"
    res_corpus = cli.main(["corpus", "--out-dir", str(out_dir), "--src-db", str(src_db)])
    assert res_corpus["chunks"] == 1
    assert (out_dir / "raw_corpus.db").exists()

    # Force a missing module to verify clean '미구현' fallback
    orig_resolve = cli._resolve_fn
    monkeypatch.setattr(cli, "_resolve_fn", lambda mod, names: None)
    res_gen = cli.main(["generate", "--out-dir", str(out_dir)])
    out_txt = capsys.readouterr().out
    assert res_gen["status"] == "not_implemented"
    assert "미구현" in out_txt

    # Verify delegation when module function exists
    called = {}

    def fake_tier_a(dbs, out_path):
        called["dbs"] = dbs
        called["out_path"] = out_path
        return {"ok": True}

    fake_mod = types.SimpleNamespace(build=fake_tier_a)
    monkeypatch.setattr(
        cli,
        "_resolve_fn",
        lambda mod, names: getattr(fake_mod, "build") if mod == "kms.eval_v2.quality_v2" else orig_resolve(mod, names),
    )
    res_ta = cli.main(["tierA", "--out-dir", str(out_dir)])
    assert res_ta == {"ok": True}
    assert called["out_path"] == out_dir / "gate_tierA.json"

