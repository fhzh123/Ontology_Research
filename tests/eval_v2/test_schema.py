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


def test_cli_non_zero_exit_on_missing_targets_and_unimplemented(tmp_path, monkeypatch, capsys):
    import pytest
    from kms.eval_v2 import cli

    empty_out = tmp_path / "empty_eval2"

    # Missing source DB -> exit code != 0
    with pytest.raises(SystemExit) as exc_corpus:
        cli.main(["corpus", "--out-dir", str(empty_out), "--src-db", str(tmp_path / "missing.db")])
    assert exc_corpus.value.code == 1

    # Missing dataset / runs / judged / dbs / artifacts -> non-zero exit codes (never silent exit 0)
    for argv in (
        ["run", "--out-dir", str(empty_out)],
        ["judge", "--out-dir", str(empty_out)],
        ["attribute", "--out-dir", str(empty_out)],
        ["tierA", "--out-dir", str(empty_out), "--v1-db", str(tmp_path / "no1.db"), "--v2-db", str(tmp_path / "no2.db")],
        ["aggregate", "--out-dir", str(empty_out)],
        ["report", "--out-dir", str(empty_out), "--docs-dir", str(tmp_path / "docs")],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code != 0

    # Dataset exists, but runs/ is empty -> judge still exits non-zero
    empty_out.mkdir(parents=True, exist_ok=True)
    ds = empty_out / "eval_dataset_v2.jsonl"
    ds.write_text(json.dumps(_base_a1(), ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_judge:
        cli.main(["judge", "--out-dir", str(empty_out)])
    assert exc_judge.value.code == 1

    # Unimplemented module/function -> exit code 2 with '미구현' on stderr
    def raise_missing(name):
        raise ImportError(f"No module named {name!r}")

    monkeypatch.setattr(cli.importlib, "import_module", raise_missing)
    with pytest.raises(SystemExit) as exc_unimp:
        cli.main(["generate", "--out-dir", str(empty_out)])
    assert exc_unimp.value.code == 2
    assert "미구현" in capsys.readouterr().err


def test_cli_invokes_real_eval_v2_module_signatures_end_to_end(tmp_path, monkeypatch):
    """Execute CLI steps against the real kms.eval_v2 functions (LLM=0) to verify exact signature compatibility."""
    import dataclasses
    import inspect
    import sqlite3
    from pathlib import Path

    from kms import llm as llm_mod
    from kms.config import get_settings
    from kms.eval_v2 import cli, generate as gen_mod, qc as qc_mod, systems as sys_mod
    from kms.models import Answer, Citation

    # Force offline LLM so zero network/API calls can occur
    offline_settings = dataclasses.replace(get_settings(), provider="offline", model="offline", cache_dir=tmp_path / "llm_cache")
    monkeypatch.setattr(llm_mod, "_llm", llm_mod.LLMClient(offline_settings))

    # Build a synthetic KMS SQLite DB with real schema.sql (satisfies corpus, systems, judge, attribute, quality_v2)
    repo_root = Path(__file__).resolve().parents[2]
    schema_sql = (repo_root / "kms" / "schema.sql").read_text(encoding="utf-8")
    kms_db = tmp_path / "v2_kms.db"
    conn = sqlite3.connect(kms_db)
    conn.executescript(schema_sql)
    chunk_text = "NXT 프리마켓 운영 시각은 08:00 ~ 08:50입니다."
    conn.executescript(
        f"""
        INSERT INTO onto_class(class_id,label_ko,parent_id,definition,rigidity,origin) VALUES
          ('Concept','루트',NULL,'root','rigid','seed'),
          ('Schedule','일정','Concept','schedule','rigid','seed');
        INSERT INTO onto_property(prop_id,label_ko,kind,domain,range,functional,definition,origin) VALUES
          ('timeRange','운영시각','datatype','Schedule','xsd:string',1,'time range','seed');
        INSERT INTO document(doc_id,title,filename,path,doc_type,topic,sha256,page_count) VALUES
          ('D02','매매제도','d02.pdf','/d02.pdf','교육자료','매매제도','0',3);
        INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,text,char_start,char_end) VALUES
          ('D02:p003:004','D02',3,4,'paragraph','{chunk_text}',0,{len(chunk_text)});
        INSERT INTO chunk_fts(chunk_id,text) VALUES ('D02:p003:004','{chunk_text}');
        INSERT INTO entity(entity_id,label,class_id) VALUES ('Schedule:pre','프리마켓','Schedule');
        INSERT INTO entity_alias(alias,entity_id) VALUES ('프리마켓','Schedule:pre');
        INSERT INTO claim(claim_id,subject_id,prop_id,object_id,value_text,scope,has_unmodeled_condition,status,route) VALUES
          ('C1','Schedule:pre','timeRange',NULL,'08:00 ~ 08:50','NXT',0,'ACTIVE','NEW');
        INSERT INTO claim_provenance(claim_id,chunk_id,doc_id,role,quote,span_start,span_end,verified) VALUES
          ('C1','D02:p003:004','D02','PRIMARY','08:00 ~ 08:50',16,29,1);
        """
    )
    conn.commit()
    conn.close()

    out_dir = tmp_path / "eval2"
    docs_dir = tmp_path / "docs_eval2"

    # 1) corpus -> calls real corpus.build_raw_corpus(src_db, dst_db)
    res_corpus = cli.main(["corpus", "--out-dir", str(out_dir), "--src-db", str(kms_db)])
    assert res_corpus["chunks"] == 1
    assert (out_dir / "raw_corpus.db").is_file()

    # 2) generate & qc -> signature-checked wrappers around real generate.generate & qc.run_qc (to avoid LLM calls)
    gen_sig = inspect.signature(gen_mod.generate)
    qc_sig = inspect.signature(qc_mod.run_qc)
    seen_calls: dict[str, dict] = {}

    def checked_generate(*args, **kwargs):
        bound = gen_sig.bind(*args, **kwargs)
        seen_calls["generate"] = dict(bound.arguments)
        cand_path = Path(bound.arguments["out_path"])
        rec = _base_a1()
        rec["spans"][0]["start"] = 16
        rec["spans"][0]["end"] = 29
        cand_path.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
        return {"generated": 1}

    def checked_run_qc(*args, **kwargs):
        bound = qc_sig.bind(*args, **kwargs)
        seen_calls["qc"] = dict(bound.arguments)
        od = Path(bound.arguments["out_dir"])
        rec = _base_a1()
        rec["spans"][0]["start"] = 16
        rec["spans"][0]["end"] = 29
        rec["tier"] = 1
        rec["sni"] = 0.0
        rec["qc"] = {"g1": True, "g2": True, "g3": True, "g4": True, "g5": "pending"}
        (od / "eval_dataset_v2.jsonl").write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
        manifest = {"selected": 1, "target": 1, "dataset_sha256": "abc123", "gates": {"g1": 1, "g2": 1, "g3": 1, "g4": 1}}
        (od / "dataset_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    monkeypatch.setattr(gen_mod, "generate", checked_generate)
    monkeypatch.setattr(qc_mod, "run_qc", checked_run_qc)

    cli.main(["generate", "--out-dir", str(out_dir), "--target", "1", "--limit", "5", "--doc-ids", "D02"])
    assert seen_calls["generate"]["max_candidates"] == 5
    assert seen_calls["generate"]["doc_ids"] == ["D02"]

    cli.main(["qc", "--out-dir", str(out_dir)])
    assert (out_dir / "eval_dataset_v2.jsonl").is_file()

    # 3) run -> calls REAL systems.run_system(system, regime, dataset_path, out_dir, *, db_path=..., limit=..., resume=...)
    monkeypatch.setattr(
        sys_mod,
        "_bind",
        lambda system, _conn: (
            lambda q: Answer(
                question=q,
                answer="프리마켓은 08:00 ~ 08:50에 운영됩니다. [E1]",
                status="OK",
                tier=system,
                citations=[Citation(doc_id="D02", doc_title="매매제도", page=3, chunk_id="D02:p003:004", quote="08:00 ~ 08:50", claim_id="C1")],
                trace={"evidence": {"chunk_ids": ["D02:p003:004"], "claim_ids": ["C1"]}},
            )
        ),
    )
    res_run = cli.main([
        "run",
        "--out-dir", str(out_dir),
        "--v2-db", str(kms_db),
        "--systems", "v2", "rag",
        "--regimes", "offline",
        "--limit", "1",
    ])
    assert set(res_run.keys()) == {"v2_offline", "rag_offline"}
    assert (out_dir / "runs" / "v2_offline.jsonl").is_file()
    assert (out_dir / "runs" / "rag_offline.jsonl").is_file()

    # 4) judge -> calls REAL judge.judge_run(dataset_path, run_path, out_path, corpus_db=..., llm=None)
    res_judge = cli.main(["judge", "--out-dir", str(out_dir), "--no-llm-judge"])
    assert set(res_judge.keys()) == {"v2_offline", "rag_offline"}
    judged_row = json.loads((out_dir / "judged" / "v2_offline.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert judged_row["pass"] is True
    assert judged_row["decided_at"] == "L1"

    # Also insert a synthetic failed run/judged row to exercise attribute waterfall on a failure
    fail_run = {
        "qid": "Q0001", "system": "rag", "regime": "online", "answer": "모름", "status": "UNKNOWN",
        "citations": [], "latency_ms": 2800.0, "timeout": True, "error": "timeout",
        "trace": {"evidence_chunk_ids": [], "evidence_claim_ids": [], "raw": {"llm_error": "timeout"}},
    }
    fail_judged = {
        "qid": "Q0001", "system": "rag", "regime": "online", "pass": False, "decided_at": "L1",
        "state_pred": "UNKNOWN", "state_ok": False, "vital_recall": 0.0,
        "nuggets": [{"nid": "n1", "verdict": "miss"}], "unsupported_claims": 0,
        "citation_entails": False, "abstain_ok": None, "f1_flag": False, "notes": "timeout",
    }
    (out_dir / "runs" / "rag_online.jsonl").write_text(json.dumps(fail_run, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "judged" / "rag_online.jsonl").write_text(json.dumps(fail_judged, ensure_ascii=False) + "\n", encoding="utf-8")

    # 5) attribute -> calls REAL attribute.attribute(dataset, judged_dir, runs_dir, dbs, out_path=...)
    attr_path = Path(cli.main(["attribute", "--out-dir", str(out_dir), "--v2-db", str(kms_db), "--v1-db", str(tmp_path / "none.db")]))
    assert attr_path.is_file()
    attr_rows = [json.loads(l) for l in attr_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(attr_rows) == 1 and attr_rows[0]["cause"] == "F0"

    # 6) tierA -> calls REAL quality_v2.build(dbs, out_path)
    tiera_path = Path(cli.main(["tierA", "--out-dir", str(out_dir), "--systems", "v2", "--v2-db", str(kms_db)]))
    assert tiera_path.is_file()
    assert "v2" in json.loads(tiera_path.read_text(encoding="utf-8"))["systems"]

    # 7) aggregate -> calls REAL aggregate.aggregate(dataset_path, judged_dir, runs_dir, attribution_path, out_path, n_boot=..., seed=...)
    agg_path = Path(cli.main(["aggregate", "--out-dir", str(out_dir), "--n-boot", "20", "--seed", "7"]))
    assert agg_path.is_file()
    agg_data = json.loads(agg_path.read_text(encoding="utf-8"))
    assert agg_data["calibration"] == "미보정"
    assert "v2" in agg_data["systems"] and "rag" in agg_data["systems"]

    # 8) report -> calls REAL report.build_all(out_dir, docs_dir, demo_mode=...)
    html_paths = cli.main(["report", "--out-dir", str(out_dir), "--docs-dir", str(docs_dir)])
    assert len(html_paths) == 3
    for hp in html_paths:
        assert Path(hp).is_file()


