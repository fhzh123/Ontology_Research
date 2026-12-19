"""Runner records, resume, v1 regime copy, cold cache, and uncorrected aggregation."""
from __future__ import annotations

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kms.eval_v2.aggregate import aggregate, wilson
from kms.eval_v2.systems import HttpSystem, configure_regime, open_ro, run_system
from kms.llm import get_llm
from kms.models import Answer, Citation


def _dataset(path: Path, n: int = 2) -> Path:
    rows = []
    for i in range(1, n + 1):
        rows.append({
            "qid": f"Q{i:04d}",
            "archetype": "A1" if i == 1 else "A8",
            "question": f"질문 {i}",
            "tier": 1 if i == 1 else 3,
            "spans": [] if i == 2 else [{"doc_id": "D01", "chunk_id": "D01:p001:001"}],
            "neg_certificate": [{"chunk_id": "D02:p001:001"}] if i == 2 else [],
        })
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


def _answer(question: str) -> Answer:
    return Answer(
        question=question,
        answer="답 " + question,
        status="OK",
        tier="v2",
        citations=[Citation(doc_id="D01", doc_title="문서", page=1, chunk_id="D01:p001:001", quote="근거", claim_id="C1")],
        trace={"llm_error": "timeout", "evidence": {"chunk_ids": ["D01:p001:001"], "claim_ids": ["C1"]}},
    )


def test_run_writes_the_response_contract_and_resumes(tmp_path):
    dataset = _dataset(tmp_path / "data.jsonl")
    calls = []

    def answer(question: str) -> Answer:
        calls.append(question)
        return _answer(question)

    out = tmp_path / "eval2"
    path = run_system("v2", "online", dataset, out, answer_fn=answer, limit=1)
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert path == out / "runs" / "v2_online.jsonl"
    assert set(row) == {
        "qid", "system", "regime", "answer", "status", "citations",
        "latency_ms", "timeout", "error", "trace",
    }
    assert row["timeout"] is True
    assert row["citations"][0]["chunk_id"] == "D01:p001:001"
    assert row["trace"]["evidence_chunk_ids"] == ["D01:p001:001"]
    assert row["trace"]["evidence_claim_ids"] == ["C1"]
    assert row["latency_ms"] >= 0

    run_system("v2", "online", dataset, out, answer_fn=answer)
    assert calls == ["질문 1", "질문 2"]
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["qid"] for line in lines] == ["Q0001", "Q0002"]


def test_v1_is_answered_once_and_copied_to_the_other_regime(tmp_path):
    dataset = _dataset(tmp_path / "data.jsonl", n=1)
    calls = []

    def answer(question: str) -> Answer:
        calls.append(question)
        return Answer(question=question, answer="v1", status="OK", tier="T1-facts")

    out = tmp_path / "eval2"
    run_system("v1", "offline", dataset, out, answer_fn=answer)
    online = run_system("v1", "online", dataset, out, answer_fn=answer)
    assert calls == ["질문 1"]
    row = json.loads(online.read_text(encoding="utf-8").splitlines()[0])
    assert row["regime"] == "online" and row["answer"] == "v1"
    offline = json.loads((out / "runs" / "v1_offline.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert offline["regime"] == "offline"


def test_regime_deadline_and_cold_cache(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "keep.txt").write_text("judge", encoding="utf-8")
    monkeypatch.setenv("KMS_CACHE_DIR", str(shared))
    seen = {}

    def answer(question: str) -> Answer:
        seen["deadline"] = __import__("os").environ.get("KMS_V2_DEADLINE_S")
        seen["cache"] = Path(get_llm().s.cache_dir).resolve()
        return Answer(question=question, answer="x", status="UNKNOWN", tier="v2")

    dataset = _dataset(tmp_path / "data.jsonl", n=1)
    out = tmp_path / "eval2"
    run_system("v2", "offline", dataset, out, answer_fn=answer)
    assert seen["deadline"] == "60"
    assert seen["cache"] == (out / "cache" / "v2_offline").resolve()
    assert (shared / "keep.txt").read_text(encoding="utf-8") == "judge"
    assert configure_regime("online") == 2.7
    import kms.v2.router as router
    assert router.DEADLINE_S == 2.7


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


def test_http_system_maps_fields():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode())
            body = json.dumps({"data": {"text": raw["q"], "state": "UNKNOWN"}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = httpd.server_address
        system = HttpSystem(
            f"http://{host}:{port}/ask",
            {"question": "q", "answer": "data.text", "status": "data.state"},
        )
        ans = system("사내 질문")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert ans.answer == "사내 질문"
    assert ans.status == "UNKNOWN"
    assert ans.tier == "company"


def test_aggregate_reports_accuracy_intervals_delta_and_uncorrected(tmp_path):
    dataset = tmp_path / "data.jsonl"
    dataset.write_text(
        "\n".join([
            json.dumps({"qid": "Q1", "archetype": "A1", "tier": 1, "spans": [{"doc_id": "D01"}]}),
            json.dumps({"qid": "Q2", "archetype": "A8", "tier": 3, "spans": [], "neg_certificate": [{"chunk_id": "D02:p1:1"}]}),
        ]) + "\n",
        encoding="utf-8",
    )
    judged = tmp_path / "judged"
    runs = tmp_path / "runs"
    judged.mkdir()
    runs.mkdir()

    def write(directory: Path, name: str, rows: list[dict]) -> None:
        directory.joinpath(name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    write(judged, "rag_offline.jsonl", [
        {"qid": "Q1", "system": "rag", "regime": "offline", "pass": False},
        {"qid": "Q2", "system": "rag", "regime": "offline", "pass": True},
    ])
    write(judged, "v2_offline.jsonl", [
        {"qid": "Q1", "system": "v2", "regime": "offline", "pass": True},
        {"qid": "Q2", "system": "v2", "regime": "offline", "pass": True},
    ])
    write(judged, "v1_offline.jsonl", [
        {"qid": "Q1", "system": "v1", "regime": "offline", "pass": False},
        {"qid": "Q2", "system": "v1", "regime": "offline", "pass": False},
    ])
    write(runs, "v2_offline.jsonl", [
        {"qid": "Q1", "system": "v2", "regime": "offline", "latency_ms": 1200, "timeout": False, "error": None, "trace": {"raw": {}}},
        {"qid": "Q2", "system": "v2", "regime": "offline", "latency_ms": 2800, "timeout": True, "error": None, "trace": {"raw": {"llm_error": "timeout"}}},
    ])
    attr = tmp_path / "attribution.jsonl"
    attr.write_text(json.dumps({"qid": "Q1", "system": "rag", "regime": "offline", "cause": "F6"}) + "\n", encoding="utf-8")

    out = aggregate(dataset, judged, runs, attr, tmp_path / "results.json", n_boot=200, seed=0)
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["calibration"] == "미보정"
    v2 = result["systems"]["v2"]["offline"]
    assert v2["n"] == 2
    assert v2["n_ungraded"] == 0
    assert v2["accuracy"] == 1.0
    assert v2["wilson"] == wilson(2, 2)
    assert v2["by_archetype"]["A1"]["accuracy"] == 1.0
    assert v2["by_doc"]["D02"]["n"] == 1
    assert v2["fallback_rate"] == 0.5
    assert v2["correct_within_3s_no_fallback"] == 0.5
    assert v2["latency"]["within_3s"] == 2
    assert result["systems"]["rag"]["offline"]["attribution"] == {"F6": 1}
    assert result["delta"]["offline"]["v2_minus_rag"] == 0.5
    assert result["delta"]["offline"]["v1_minus_rag"] == -0.5
    assert result["transitions"]["offline"]["v2_vs_rag"]["0_to_1"] == ["Q1"]
    assert result["transitions"]["offline"]["v2_vs_rag"]["1_to_0"] == []
    again = aggregate(dataset, judged, runs, attr, tmp_path / "results2.json", n_boot=200, seed=0)
    assert json.loads(again.read_text())["systems"]["v2"]["offline"]["cluster_bootstrap"] == v2["cluster_bootstrap"]
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and 0.2 < hi < 0.35


def test_aggregate_excludes_ungraded_pass_none_from_the_denominator(tmp_path):
    dataset = tmp_path / "data.jsonl"
    dataset.write_text(
        "\n".join([
            json.dumps({"qid": "Q1", "archetype": "A1", "tier": 1, "spans": [{"doc_id": "D01"}]}),
            json.dumps({"qid": "Q2", "archetype": "A1", "tier": 1, "spans": [{"doc_id": "D01"}]}),
            json.dumps({"qid": "Q3", "archetype": "A8", "tier": 3, "spans": [], "neg_certificate": [{"chunk_id": "D02:p1:1"}]}),
        ]) + "\n",
        encoding="utf-8",
    )
    judged = tmp_path / "judged"
    runs = tmp_path / "runs"
    judged.mkdir()
    runs.mkdir()
    judged.joinpath("v2_offline.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"qid": "Q1", "system": "v2", "regime": "offline", "pass": True},
        {"qid": "Q2", "system": "v2", "regime": "offline", "pass": False},
        {"qid": "Q3", "system": "v2", "regime": "offline", "pass": None},
    ]), encoding="utf-8")
    judged.joinpath("rag_offline.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"qid": "Q1", "system": "rag", "regime": "offline", "pass": False},
        {"qid": "Q2", "system": "rag", "regime": "offline", "pass": False},
        {"qid": "Q3", "system": "rag", "regime": "offline", "pass": None},
    ]), encoding="utf-8")
    runs.joinpath("v2_offline.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"qid": "Q1", "system": "v2", "regime": "offline", "latency_ms": 1000, "timeout": False, "error": None, "trace": {"raw": {}}},
        {"qid": "Q2", "system": "v2", "regime": "offline", "latency_ms": 1100, "timeout": False, "error": None, "trace": {"raw": {}}},
        {"qid": "Q3", "system": "v2", "regime": "offline", "latency_ms": 1200, "timeout": False, "error": None, "trace": {"raw": {}}},
    ]), encoding="utf-8")
    attr = tmp_path / "attribution.jsonl"
    attr.write_text(json.dumps({"qid": "Q3", "system": "v2", "regime": "offline", "cause": "UNGRADED"}) + "\n", encoding="utf-8")

    result = json.loads(aggregate(dataset, judged, runs, attr, tmp_path / "results.json", n_boot=50, seed=0).read_text(encoding="utf-8"))
    v2 = result["systems"]["v2"]["offline"]
    assert v2["n"] == 2
    assert v2["n_ungraded"] == 1
    assert v2["passed"] == 1
    assert v2["accuracy"] == 0.5
    assert v2["wilson"] == wilson(1, 2)
    assert v2["by_archetype"]["A1"]["n"] == 2
    assert "A8" not in v2["by_archetype"]
    assert v2["latency"]["n"] == 3
    assert v2["attribution"] == {"UNGRADED": 1}
    assert result["systems"]["rag"]["offline"]["n_ungraded"] == 1
    assert result["delta"]["offline"]["v2_minus_rag"] == 0.5
    assert result["transitions"]["offline"]["v2_vs_rag"]["0_to_1"] == ["Q1"]
    assert "Q3" not in result["transitions"]["offline"]["v2_vs_rag"]["0_to_1"]
    assert "Q3" not in result["transitions"]["offline"]["v2_vs_rag"]["1_to_0"]
