"""Golden CQ integrity and the offline eval harness."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

import pymupdf

from kms.config import get_settings
from kms.eval.run import GOLDEN_PATH, TYPES, load_golden, run_eval
from kms.models import Answer, Citation

PDF_DIR = Path("/Users/selectstar/Github/Ontology_Research")
ALLOWED = set(TYPES)


def _pages() -> dict[tuple[str, int], str]:
    pdfs = sorted(PDF_DIR.glob("*.pdf"), key=lambda p: int(p.name.split(".")[0].strip()))
    found = {}
    for i, path in enumerate(pdfs, 1):
        doc = pymupdf.open(path)
        for n, page in enumerate(doc, 1):
            found[(f"D{i:02d}", n)] = page.get_text("text") or ""
        doc.close()
    return found


def _oracle(cqs):
    by_q = {cq["question"]: cq for cq in cqs}

    def answer(question: str) -> Answer:
        cq = by_q[question]
        if cq["type"] == "unknown":
            return Answer(question=question, answer="UNKNOWN", status="UNKNOWN", tier="T3-retrieval")
        seen = set()
        cites = []
        for src in cq["source"]:
            key = (src["doc_id"], src["page"])
            if key in seen:
                continue
            seen.add(key)
            cites.append(
                Citation(
                    doc_id=src["doc_id"],
                    doc_title=src["doc_id"],
                    page=src["page"],
                    chunk_id=f"{src['doc_id']}:p{src['page']:03d}:001",
                    quote=src["quote"],
                )
            )
        status = "CONFLICT" if cq["type"] == "conflict" else "OK"
        return Answer(
            question=question,
            answer=cq["expected_answer"],
            status=status,
            tier="T1-facts",
            citations=cites,
        )

    return answer


def test_golden_schema_and_coverage():
    rows = load_golden()
    assert 40 <= len(rows) <= 60
    ids = [r["id"] for r in rows]
    questions = [r["question"] for r in rows]
    assert ids == [f"CQ{i:02d}" for i in range(1, len(rows) + 1)]
    assert len(set(questions)) == len(questions)
    counts = Counter(r["type"] for r in rows)
    assert set(counts) == ALLOWED
    assert counts["unknown"] >= 4
    assert counts["conflict"] >= 2
    assert counts["negative"] >= 5
    assert counts["procedure"] >= 4
    assert counts["compare"] >= 4
    assert counts["time"] >= 5
    assert counts["numeric"] >= 5
    diffs = {r["difficulty"] for r in rows}
    assert diffs == {"easy", "mid", "hard"}
    for row in rows:
        assert set(row) == {"id", "question", "type", "expected_answer", "must_contain", "source", "difficulty"}
        assert row["type"] in ALLOWED
        if row["type"] == "unknown":
            assert row["expected_answer"] == "UNKNOWN"
            assert row["must_contain"] == []
            assert row["source"] == []
            continue
        assert row["source"], row["id"]
        assert row["must_contain"], row["id"]
        for needle in row["must_contain"]:
            assert needle in row["expected_answer"]
        docs = {s["doc_id"] for s in row["source"]}
        if row["type"] == "conflict":
            assert len(docs) >= 2


def test_quotes_are_exact_pdf_substrings():
    pages = _pages()
    for row in load_golden():
        for src in row["source"]:
            assert src["doc_id"] not in {"D09", "D10"}
            text = pages[(src["doc_id"], src["page"])]
            assert src["quote"] in text, row["id"]
            assert len(src["quote"]) >= 4


def test_oracle_passes_and_writes_result(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    cqs = load_golden()
    conn = sqlite3.connect(":memory:")
    summary = run_eval(conn, _oracle(cqs))
    assert summary["pass_rate"] == 1.0
    assert summary["n"] == len(cqs)
    assert summary["must_contain_rate"] == 1.0
    assert summary["unknown_accuracy"] == 1.0
    assert summary["citation_accuracy"] == 1.0
    assert summary["gates"]["positive_cq_pass_rate"] == 1.0
    assert summary["gates"]["unknown_cq_pass_rate"] == 1.0
    assert summary["scoring"] == "rule"
    assert summary["llm_used"] is False
    assert summary["db_grounding"] is None
    assert summary["tier_distribution"]["T1-facts"] == len(cqs) - sum(1 for c in cqs if c["type"] == "unknown")
    assert summary["latency"]["within_3s_rate"] == 1.0
    assert summary["latency"]["sla_ms"] == 3000
    assert summary["latency"]["n"] == len(cqs)
    assert summary["llm_calls"]["missing"] == len(cqs)
    assert summary["llm_calls"]["total"] == 0
    path = Path(summary["result_path"])
    assert path == tmp_path / "eval" / "eval_result.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert len(payload["items"]) == len(cqs)
    assert all(it["passed"] for it in payload["items"])
    assert all(it["within_3s"] and it["latency_ms"] is not None for it in payload["items"])
    assert get_settings().out_dir == tmp_path


def test_unknown_dummy_passes_only_unknown_items(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))

    def dummy(question: str) -> dict:
        return {"question": question, "answer": "모름", "status": "UNKNOWN", "tier": "T3-retrieval"}

    summary = run_eval(sqlite3.connect(":memory:"), dummy)
    unknown_n = summary["by_type"]["unknown"]["n"]
    assert summary["by_type"]["unknown"]["pass_rate"] == 1.0
    assert summary["passed"] == unknown_n
    assert summary["gates"]["positive_cq_pass_rate"] == 0.0
    assert summary["tier_distribution"] == {"T3-retrieval": summary["n"]}


def test_missing_citation_fails_sourced_item(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    cqs = load_golden()

    def bare(question: str) -> Answer:
        cq = next(c for c in cqs if c["question"] == question)
        status = "UNKNOWN" if cq["type"] == "unknown" else "OK"
        return Answer(question=question, answer=cq["expected_answer"], status=status, tier="T2-sql")

    summary = run_eval(None, bare)
    sourced = [c for c in cqs if c["source"]]
    assert summary["passed"] == summary["n"] - len(sourced)


def test_answer_fn_error_is_a_failed_item(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))

    def boom(question: str):
        raise RuntimeError(question)

    summary = run_eval(None, boom)
    assert summary["passed"] == 0
    payload = json.loads(Path(summary["result_path"]).read_text(encoding="utf-8"))
    assert all(it["error"] for it in payload["items"])
    assert all(it["latency_ms"] is not None and it["within_3s"] is False for it in payload["items"])


def test_offline_llm_flag_does_not_replace_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_LLM_PROVIDER", "offline")
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    summary = run_eval(None, _oracle(load_golden()), use_llm=True)
    assert summary["pass_rate"] == 1.0
    assert summary["scoring"] == "rule"
    assert summary["llm_used"] is False


def test_db_grounding_counts_exact_chunk_quotes(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    cq = next(c for c in load_golden() if c["source"])
    src = cq["source"][0]
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE chunk (doc_id TEXT, page INTEGER, text TEXT)")
    conn.execute(
        "INSERT INTO chunk VALUES (?, ?, ?)",
        (src["doc_id"], src["page"], "앞부분 " + src["quote"] + " 뒷부분"),
    )
    summary = run_eval(conn, _oracle(load_golden()))
    grounding = summary["db_grounding"]
    assert grounding["grounded"] >= 1
    assert grounding["grounding_rate"] < 1.0
    assert summary["pass_rate"] == 1.0
