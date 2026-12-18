"""Latency columns, the three-way comparison table, and the v1 36-id gate."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kms.eval.compare import (
    BASELINE_PATH,
    FROZEN_PATH,
    HttpAnswerer,
    check_regression,
    compare,
    load_frozen_ids,
)
from kms.eval.run import SLA_MS, load_golden, run_eval
from kms.models import Answer
from tests.eval.test_golden import _oracle

FROZEN = (
    "CQ01", "CQ04", "CQ05", "CQ07", "CQ08", "CQ09", "CQ10", "CQ11", "CQ12", "CQ13",
    "CQ15", "CQ18", "CQ19", "CQ20", "CQ22", "CQ23", "CQ27", "CQ28", "CQ30", "CQ31",
    "CQ34", "CQ35", "CQ36", "CQ37", "CQ38", "CQ39", "CQ44", "CQ45", "CQ46", "CQ48",
    "CQ49", "CQ54", "CQ55", "CQ56", "CQ57", "CQ58",
)
MANAGER_BASELINE = Path(
    "/Users/selectstar/Github/.worktrees/Ontology_Engineering-Manager/out/v1_full/eval/eval_result.json"
)


def _serve(handler):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def test_latency_over_sla_and_trace_llm_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    cqs = load_golden()[:3]
    monkeypatch.setattr("kms.eval.run.load_golden", lambda path=None: cqs)
    clock = {"t": 0.0}

    def perf():
        clock["t"] += 2.0
        return clock["t"]

    monkeypatch.setattr("kms.eval.run.time.perf_counter", perf)

    def answer(question: str) -> Answer:
        return Answer(question=question, answer="x", status="OK", tier="T1-facts", trace={"llm_calls": 2})

    summary = run_eval(None, answer)
    assert summary["latency"]["p50_ms"] == 2000.0
    assert summary["latency"]["p95_ms"] == 2000.0
    assert summary["latency"]["within_3s_rate"] == 1.0
    assert summary["llm_calls"] == {"total": 6, "mean": 2.0, "missing": 0}
    assert all(it["llm_calls"] == 2 and it["within_3s"] for it in summary["items"])

    clock["t"] = 0.0

    def jump():
        clock["t"] += SLA_MS / 1000.0 + 0.5
        return clock["t"]

    monkeypatch.setattr("kms.eval.run.time.perf_counter", jump)
    slow = run_eval(None, answer)
    assert slow["latency"]["within_3s"] == 0
    assert slow["latency"]["within_3s_rate"] == 0.0
    assert all(it["within_3s"] is False and it["latency_ms"] > SLA_MS for it in slow["items"])


def test_http_answerer_maps_dotted_fields():
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen["body"] = json.loads(raw.decode())
            seen["auth"] = self.headers.get("X-Test")
            body = json.dumps(
                {"result": {"text": "사내답"}, "meta": {"calls": 1}},
                ensure_ascii=False,
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    httpd = _serve(Handler)
    try:
        host, port = httpd.server_address
        fn = HttpAnswerer(
            f"http://{host}:{port}/answer",
            request_fields={"q": "{question}", "lang": "ko"},
            response_fields={"answer": "result.text", "llm_calls": "meta.calls"},
            headers={"X-Test": "1"},
            timeout=5,
        )
        ans = fn("매매시간")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert seen["body"] == {"q": "매매시간", "lang": "ko"}
    assert seen["auth"] == "1"
    assert ans.answer == "사내답"
    assert ans.status == "OK"
    assert ans.tier == "company"
    assert ans.citations == []
    assert ans.trace["llm_calls"] == 1


def test_http_answerer_transport_error_raises():
    fn = HttpAnswerer("http://127.0.0.1:1/answer", timeout=0.2)
    with pytest.raises(Exception):
        fn("질문")


def test_http_answerer_rejects_bad_citations():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            body = json.dumps({"answer": "x", "citations": [{"doc_id": "D01"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    httpd = _serve(Handler)
    try:
        host, port = httpd.server_address
        fn = HttpAnswerer(f"http://{host}:{port}/answer", timeout=5)
        with pytest.raises(Exception):
            fn("질문")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_compare_writes_json_and_html(tmp_path, monkeypatch):
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))
    cqs = load_golden()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode())
            body = json.dumps({"answer": raw["question"], "status": "UNKNOWN", "calls": 0}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    httpd = _serve(Handler)
    try:
        host, port = httpd.server_address
        company = HttpAnswerer(
            f"http://{host}:{port}/answer",
            response_fields={"answer": "answer", "status": "status", "llm_calls": "calls"},
            timeout=5,
        )
        report = compare({"v1": _oracle(cqs), "v2": _oracle(cqs), "company": company}, conn=None)
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert report["systems"] == ["v1", "v2", "company"]
    assert report["summary"]["v1"]["pass_rate"] == 1.0
    assert report["summary"]["v1"]["within_3s_rate"] == 1.0
    assert report["summary"]["company"]["p50_ms"] is not None
    row = report["rows"][0]
    assert set(row["company"]) == {"status", "tier", "latency_ms", "llm_calls", "passed", "llm_correct"}
    assert row["company"]["tier"] == "company"
    assert row["company"]["llm_calls"] == 0
    assert Path(report["json_path"]) == tmp_path / "eval" / "compare.json"
    html = Path(report["html_path"]).read_text(encoding="utf-8")
    assert "v1 / v2 / 사내 시스템" in html
    assert "CQ01" in html
    saved = json.loads(Path(report["json_path"]).read_text(encoding="utf-8"))
    assert saved["summary"]["v2"]["pass_rate"] == 1.0
    assert (tmp_path / "eval" / "compare_company.json").is_file()
    assert not (tmp_path / "eval" / "eval_result.json").exists()
    assert report["regression"]["v1"]["passed"] is False
    assert len(report["regression"]["v1"]["ungraded"]) == 36


def test_frozen_ids_are_the_v1_llm_correct_36():
    committed = json.loads(FROZEN_PATH.read_text(encoding="utf-8"))
    assert committed["ids"] == list(FROZEN)
    assert committed["n"] == 36
    assert load_frozen_ids(FROZEN_PATH) == list(FROZEN)
    for path in (BASELINE_PATH, MANAGER_BASELINE):
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        live = [it["id"] for it in data["items"] if it.get("llm_correct") is True]
        assert live == list(FROZEN)
        assert load_frozen_ids(path) == list(FROZEN)
    if not BASELINE_PATH.is_file():
        assert load_frozen_ids() == list(FROZEN)


def test_regression_gate_holds_only_when_all_36_stay_correct():
    ids = load_frozen_ids(FROZEN_PATH)
    held = [{"id": qid, "llm_correct": True} for qid in ids]
    held.append({"id": "CQ02", "llm_correct": False})
    ok = check_regression(held, ids)
    assert ok["passed"] is True
    assert ok["lost"] == []
    assert ok["frozen"] == 36

    lost_items = [dict(it) for it in held]
    lost_items[0]["llm_correct"] = False
    lost = check_regression(lost_items, ids)
    assert lost["passed"] is False
    assert lost["lost"] == [ids[0]]

    ungraded_items = [dict(it) for it in held]
    del ungraded_items[0]["llm_correct"]
    ungraded = check_regression(ungraded_items, ids)
    assert ungraded["passed"] is False
    assert ungraded["ungraded"] == [ids[0]]

    missing = check_regression(held[1:], ids)
    assert missing["passed"] is False
    assert missing["missing"] == [ids[0]]

    short = check_regression(held[:10], held_ids := [it["id"] for it in held[:10]])
    assert short["passed"] is False
    assert short["frozen"] == len(held_ids)


def test_compare_rejects_empty_systems():
    with pytest.raises(ValueError):
        compare({})
