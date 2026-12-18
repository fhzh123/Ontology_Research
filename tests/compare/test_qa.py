"""Schema shape, cold-cache isolation, and the rubric table. No network."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from kms.compare.qa import (
    JUDGE_MODEL,
    RUBRIC,
    RUBRIC_KEYS,
    _prepare_cold,
    build,
    open_ro,
    presentation_order,
)
from kms.config import REPO_ROOT
from kms.eval.run import TYPES, load_golden
from kms.llm import get_llm
from kms.models import Answer, Citation

SCHEMA = REPO_ROOT / "out" / "compare" / "schema"


def _answer(marker: str, calls: list):
    def fn(question: str) -> Answer:
        calls.append((marker, Path(get_llm().s.cache_dir).resolve()))
        return Answer(
            question=question,
            answer=marker,
            status="OK",
            tier="T1-facts",
            citations=[
                Citation(doc_id="D01", doc_title="문서", page=1, chunk_id="D01:p001:001", quote=marker, claim_id="C1")
            ],
            trace={"llm_calls": 1 if marker == "v2" else 3},
        )

    return fn


def _rubric(cq, order, answers):
    label = order[0][0] if cq["id"] == "CQ01" else order[1][0]
    scores = {}
    for lab, _name in order:
        point = 5 if lab == label else 2
        scores[lab] = {key: point for key in RUBRIC_KEYS}
    return {"winner": label, "reason": cq["id"], "scores": scores}


def test_schema_samples_match_the_rubric_and_system_wrapper():
    qa = json.loads((SCHEMA / "qa_v1.sample.json").read_text(encoding="utf-8"))
    qa2 = json.loads((SCHEMA / "qa_v2.sample.json").read_text(encoding="utf-8"))
    qual = json.loads((SCHEMA / "qualitative.sample.json").read_text(encoding="utf-8"))
    assert qa["kind"] == "qa" and qa["latency_mode"] == "cold" and qa["judge_model"] == JUDGE_MODEL
    body = qa["systems"]["v1"]
    assert set(qa2["systems"]) == {"v2"}
    for key in ("db", "answer_cache", "n", "limit", "latency", "llm_calls", "rule", "llm", "regression", "by_type", "items"):
        assert key in body
    assert set(body["by_type"]) == set(TYPES)
    item = body["items"][0]
    for key in (
        "id", "type", "difficulty", "question", "answer", "status", "tier", "citations",
        "latency_ms", "llm_calls", "within_3s", "passed", "llm_correct", "llm_reason", "error",
    ):
        assert key in item
    cite = item["citations"][0]
    assert set(cite) == {"doc_id", "doc_title", "page", "chunk_id", "quote", "claim_id"}
    assert qual["rubric"] == RUBRIC
    assert set(qual["systems"]) == {"v1", "v2"}
    assert set(qual["head_to_head"]) == {"wins", "draws", "ungraded", "n"}
    assert set(qual["examples"]) == {"v2_better", "v1_better"}
    row = qual["items"][0]
    assert [step["label"] for step in row["presentation"]] == ["A", "B"]
    card = qual["examples"]["v2_better"][0]
    for key in ("id", "type", "question", "reason", "margin", "scores", "answers"):
        assert key in card


def test_build_uses_a_cold_cache_and_writes_the_three_files(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "keep.txt").write_text("judge-cache", encoding="utf-8")
    monkeypatch.setenv("KMS_CACHE_DIR", str(shared))
    calls = []
    out = tmp_path / "compare"
    dest = build(
        out,
        limit=2,
        answers={"v1": _answer("v1", calls), "v2": _answer("v2", calls)},
        use_llm=False,
        rubric_fn=_rubric,
        seed=0,
    )
    assert dest == out / "qualitative.json"
    assert (shared / "keep.txt").read_text(encoding="utf-8") == "judge-cache"
    assert os.environ["KMS_CACHE_DIR"] == str(shared)
    assert [marker for marker, _path in calls] == ["v1", "v1", "v2", "v2"]
    v1_dirs = {path for marker, path in calls if marker == "v1"}
    v2_dirs = {path for marker, path in calls if marker == "v2"}
    assert v1_dirs == {(out / "cache" / "v1").resolve()}
    assert v2_dirs == {(out / "cache" / "v2").resolve()}
    assert not (out / "eval" / "eval_result.json").exists()

    qa = json.loads((out / "qa_v1.json").read_text(encoding="utf-8"))
    assert set(qa["systems"]) == {"v1"}
    body = qa["systems"]["v1"]
    assert body["n"] == 2 and body["limit"] == 2
    assert [it["id"] for it in body["items"]] == ["CQ01", "CQ02"]
    assert body["items"][0]["citations"][0]["quote"] == "v1"
    assert body["items"][0]["llm_calls"] == 3
    assert body["latency"]["within_3s_rate"] == 1.0
    assert body["llm"]["used"] is False and body["llm"]["model"] == JUDGE_MODEL
    assert body["regression"]["frozen"] == 36 and body["regression"]["passed"] is False
    assert "CQ01" in body["regression"]["ungraded"]
    assert set(body["by_type"]) == set(TYPES)

    qual = json.loads(dest.read_text(encoding="utf-8"))
    assert qual["order_seed"] == 0
    assert qual["head_to_head"]["n"] == 2
    assert qual["head_to_head"]["ungraded"] == 0
    assert sum(qual["head_to_head"]["wins"].values()) + qual["head_to_head"]["draws"] == 2
    for row in qual["items"]:
        expected = presentation_order(row["id"], ["v1", "v2"], 0)
        assert [(step["label"], step["system"]) for step in row["presentation"]] == expected
        winner = next(step["system"] for step in row["presentation"] if step["label"] == row["winner_label"])
        assert row["winner"] == winner
        assert row["answers"][winner]["citations"][0]["quote"] == winner
        assert row["scores"][winner]["accuracy"] == 5
        assert row["scores"][winner]["unsupported"] == 5
    assert len(load_golden()) == 58


def test_without_a_judge_every_item_stays_ungraded(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_CACHE_DIR", str(tmp_path / "shared"))
    out = tmp_path / "compare"
    dest = build(out, limit=1, answers={"v1": _answer("v1", []), "v2": _answer("v2", [])}, use_llm=False)
    qual = json.loads(dest.read_text(encoding="utf-8"))
    assert qual["head_to_head"]["ungraded"] == 1
    assert qual["items"][0]["error"] == "not graded"
    assert qual["items"][0]["winner"] is None
    assert qual["examples"] == {"v2_better": [], "v1_better": []}


def test_open_ro_rejects_writes(tmp_path):
    path = tmp_path / "kms.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE chunk (doc_id TEXT)")
    conn.commit()
    conn.close()
    ro = open_ro(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("INSERT INTO chunk VALUES ('D01')")
    finally:
        ro.close()


def test_cold_cache_cannot_overlap_the_judge_cache(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    with pytest.raises(RuntimeError):
        _prepare_cold(shared / "nested", shared)
    assert shared.is_dir()


def test_missing_database_is_not_created(tmp_path):
    missing = tmp_path / "absent.db"
    with pytest.raises(FileNotFoundError):
        build(tmp_path / "out", dbs={"v1": missing}, use_llm=False)
    assert not missing.exists()
