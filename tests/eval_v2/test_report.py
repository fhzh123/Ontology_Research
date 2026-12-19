"""EVAL2 report pages: demo + real-data paths, offline-only, escaping, dynamic system columns. Owner: Engineer_1 (t4y)."""
import json
import re

import pytest

from kms.eval_v2 import report, report_demo

PAGES = ["dataset_pipeline.html", "eval_pipeline.html", "results.html"]


def _read(p):
    return p.read_text(encoding="utf-8")


def test_demo_build_writes_three_self_contained_pages(tmp_path):
    paths = report.build_all(tmp_path / "none", tmp_path / "docs", demo_mode=True)
    assert [p.name for p in paths] == PAGES
    for p in paths:
        h = _read(p)
        assert h.startswith("<!doctype html>") and 'lang="ko"' in h
        assert "예시 데이터입니다" in h                                    # fake data is always disclosed
        assert not re.search(r"https?://|<script[^>]+src=|<link[^>]+href=|@import|url\(", h), p.name   # offline single file
        assert len(h) < 400_000
        assert not re.search(r"</a>\s*→|→\s*</a>", h)                    # no arrow-after-link
        assert "gradient(" not in h.replace("linear-gradient(var(--rule),var(--rule))", "")   # no decorative gradients
        for other in PAGES:
            assert f'href="{other}"' in h                                 # cross navigation
    assert 'aria-current="page"' in _read(paths[0])


def test_demo_pages_carry_the_required_disclosures(tmp_path):
    paths = report.build_all(tmp_path / "none", tmp_path / "docs", demo_mode=True)
    ds, ev, rs = (_read(p) for p in paths)
    assert "pending" in ds and "사람 검증을 거치지 않았습니다" in ds         # G5 is never shown as human-verified
    assert all(g in ds for g in ("G1", "G2", "G3", "G4", "G5"))
    assert "L1" in ev and "L3" in ev and "F6" in ev and "같은 계열" in ev
    assert "미보정" in rs and "Online" in rs and "Offline" in rs


def test_waterfall_stops_at_the_attributed_stage():
    cases = {c["dataset"]["qid"]: c for c in report_demo.eval_cases()}
    h = report._case_html(0, cases["Q0063"])                              # F6
    stop = re.findall(r'<li class="stop"><b>(F\d)</b>', h)
    assert stop == ["F6"] and h.count('class="pass"') == 5
    h = report._case_html(0, cases["Q0047"])                              # F0 ends it: later stages not run
    assert re.findall(r'<li class="stop"><b>(F\d)</b>', h) == ["F0"] and h.count('class="skip"') == 5
    h = report._case_html(0, cases["Q0071"])                              # rag has no TBox/ABox
    assert "온톨로지가 없어 해당하지 않습니다" not in h                    # passing answer shows no waterfall
    rag_fail = json.loads(json.dumps(cases["Q0031"]))
    rag_fail["attr"]["cause"] = "F5"
    assert report._case_html(0, rag_fail).count("해당 없음") == 2     # F3/F4 do not apply to rag


def test_layers_after_the_deciding_layer_are_skipped():
    c = report_demo.eval_cases()[0]                                       # decided at L1
    h = report._case_html(0, c)
    assert h.count("앞 층에서 판정이 끝나 거치지 않았습니다") == 2


def _fixture(tmp_path):
    out = tmp_path / "eval2"
    (out / "runs").mkdir(parents=True)
    (out / "judged").mkdir()
    cases = report_demo.eval_cases()
    ds = [dict(c["dataset"], question=c["dataset"]["question"], spans=[], scope={}) for c in cases]
    ds[0]["question"] = "<script>alert(1)</script> 질문"
    (out / "eval_dataset_v2.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ds), encoding="utf-8")
    for c in cases:
        s, g = c["run"]["system"], c["run"]["regime"]
        for sub, rec in (("runs", c["run"]), ("judged", c["judged"])):
            with open(out / sub / f"{s}_{g}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    (out / "attribution.jsonl").write_text("\n".join(json.dumps(c["attr"], ensure_ascii=False) for c in cases), encoding="utf-8")
    res = report_demo.results()
    res["systems"]["company"] = json.loads(json.dumps(res["systems"]["rag"]))
    (out / "results.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return out


def test_real_files_replace_demo_and_html_is_escaped(tmp_path):
    out = _fixture(tmp_path)
    paths = report.build_all(out, tmp_path / "docs")
    ds, ev, rs = (_read(p) for p in paths)
    assert "예시 데이터입니다" not in ds                  # dataset present (manifest/qc absent) → real mode, no crash
    assert "<script>alert(1)</script>" not in ev and "&lt;script&gt;alert(1)&lt;/script&gt;" in ev
    assert "예시 데이터입니다" not in rs                  # results.json present → real
    assert "예시 데이터입니다" not in ev


def test_system_columns_follow_the_data(tmp_path):
    out = _fixture(tmp_path)
    rs = _read(report.build_all(out, tmp_path / "docs")[2])
    assert "<th>company</th>" in rs
    head = re.search(r"<thead><tr><th>Offline</th>(.*?)</tr></thead>", rs).group(1)
    assert re.findall(r"<th>(\w+)</th>", head) == ["v1", "v2", "rag", "company"]


def test_cell_accepts_float_or_dict_and_computes_wilson():
    assert report.cell(0.5)["value"] == 0.5 and report.cell(0.5)["lo"] is None
    c = report.cell({"value": 0.5, "n": 100})
    assert 0.40 < c["lo"] < 0.41 and 0.59 < c["hi"] < 0.60
    assert report.cell(None) is None


def test_highlight_marks_spans_and_escapes():
    t = "a<b 08:00 ~ 08:50 c"
    i = t.index("08:00")
    h = report.highlight(t, [{"sid": "s1", "start": i, "end": i + 13, "text": "08:00 ~ 08:50"}])
    assert '<mark data-s="s1">08:00 ~ 08:50</mark>' in h and "a&lt;b" in h
