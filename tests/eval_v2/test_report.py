"""EVAL2 report pages. Real-shape inputs come from the producers themselves (aggregate.aggregate, real gate_tierA.json). Owner: Engineer_1 (t4y)."""
import json
import pathlib
import re

from kms.eval_v2 import aggregate, report, report_demo

PAGES = ["dataset_pipeline.html", "eval_pipeline.html", "results.html"]
FIX = pathlib.Path(__file__).parent / "fixtures"


def _read(p):
    return p.read_text(encoding="utf-8")


def _wl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_demo_build_writes_three_self_contained_pages(tmp_path):
    paths = report.build_all(tmp_path / "none", tmp_path / "docs", demo_mode=True)
    assert [p.name for p in paths] == PAGES
    for p in paths:
        h = _read(p)
        assert h.startswith("<!doctype html>") and 'lang="ko"' in h
        assert "예시 데이터입니다" in h
        assert not re.search(r"https?://|<script[^>]+src=|<link[^>]+href=|@import|url\(", h), p.name
        assert len(h) < 400_000
        assert not re.search(r"</a>\s*→|→\s*</a>", h)
        assert "gradient(" not in h.replace("linear-gradient(var(--rule),var(--rule))", "")
        assert 'class="skiplink" href="#main"' in h and '<main id="main"' in h          # skip link
        for other in PAGES:
            assert f'href="{other}"' in h
    assert 'aria-current="page"' in _read(paths[0])


def test_every_tab_and_panel_is_named(tmp_path):
    for p in report.build_all(tmp_path / "none", tmp_path / "docs", demo_mode=True):
        h = _read(p)
        assert not re.search(r'role="tablist"(?![^>]*aria-label)', h), p.name
        for pane in re.findall(r'<div class="pane[^>]*role="tabpanel"[^>]*>', h):
            assert "aria-labelledby=" in pane, pane
        for region in re.findall(r'<div class="[^"]*tablewrap[^"]*"[^>]*tabindex="0"[^>]*>', h):
            assert 'role="region"' in region and "aria-label=" in region


def test_demo_pages_carry_the_required_disclosures(tmp_path):
    ds, ev, rs = (_read(p) for p in report.build_all(tmp_path / "none", tmp_path / "docs", demo_mode=True))
    assert "pending" in ds and "사람 검증을 거치지 않았습니다" in ds
    assert all(g in ds for g in ("G1", "G2", "G3", "G4", "G5"))
    assert "버리는 경우는 G1 실패, 오류, 누수, 너무 쉬운 기권 문항" in ds and "Tier 1로 내릴 뿐" in ds
    assert "L1" in ev and "L3" in ev and "F6" in ev and "같은 계열" in ev
    assert "미보정" in rs and "Online" in rs and "Offline" in rs
    assert "%p" in rs and "BM25 상위 5개 청크 + Haiku 리더" in rs and "마우스를 올" not in rs
    assert "못 푸는 Tier 3" not in rs


def test_source_is_rendered_for_display_but_offsets_survive():
    sp = report_demo.specimen()
    text, spans = sp["_chunks"]["D02:p003:004"], [s for s in sp["spans"] if s["chunk_id"] == "D02:p003:004"]
    h = report.highlight(text, spans)
    assert "│" in h and "|---" not in h and "<br" not in h and '<mark data-s="s1">08:00 ~ 08:50</mark>' in h
    t2 = sp["_chunks"]["D02:p005:009"]
    h2 = report.highlight(t2, [s for s in sp["spans"] if s["chunk_id"] == "D02:p005:009"])
    assert "&lt;br" not in h2 and "<br" not in h2 and "\n" in h2
    disp, m = report.prettify(text)
    s1 = spans[0]
    assert disp[m[s1["start"]]:m[s1["end"]]] == "08:00 ~ 08:50" and len(m) == len(text) + 1


def test_waterfall_stops_at_the_attributed_stage():
    cases = {c["dataset"]["qid"]: c for c in report_demo.eval_cases()}
    h = report._case_html(0, dict(cases["Q0063"], cause="F6"))
    assert re.findall(r'<li class="stop"><b>(F\d)</b>', h) == ["F6"] and h.count('class="pass"') == 5
    h = report._case_html(0, dict(cases["Q0047"], cause="F0"))
    assert re.findall(r'<li class="stop"><b>(F\d)</b>', h) == ["F0"] and h.count('class="skip"') == 5
    assert "통과한 답이라 귀속할 실패가 없습니다" in report._case_html(0, dict(cases["Q0071"], cause="PASS"))
    rag_fail = json.loads(json.dumps(cases["Q0031"]))
    rag_fail["cause"] = "F5"
    assert report._case_html(0, rag_fail).count("해당 없음") == 3


def test_ungraded_answers_are_marked_not_failed():
    c = json.loads(json.dumps(report_demo.eval_cases()[1]))
    c["judged"].update(pass_=None)
    c["judged"]["pass"] = None
    c["cause"] = "UNGRADED"
    h = report._case_html(0, c)
    assert "채점 보류" in h and "분모에서도 빠집니다" in h


def test_layers_after_the_deciding_layer_are_skipped():
    h = report._case_html(0, dict(report_demo.eval_cases()[0], cause="PASS"))
    assert h.count("앞 층에서 판정이 끝나 거치지 않았습니다") == 2


def _real_files(tmp_path):
    """Dataset/runs/judged/attribution as the producers write them, then results.json via the real aggregate()."""
    out = tmp_path / "eval2"
    cases = report_demo.eval_cases()
    ds = [dict(c["dataset"], tier=1 + i % 3) for i, c in enumerate(cases)]
    ds[0]["question"] = "<script>alert(1)</script> 질문"
    _wl(out / "eval_dataset_v2.jsonl", ds)
    for c in cases:
        s, g = c["run"]["system"], c["run"]["regime"]
        _wl(out / "runs" / f"{s}_{g}.jsonl", [c["run"]])
        _wl(out / "judged" / f"{s}_{g}.jsonl", [c["judged"]])
    _wl(out / "attribution.jsonl", [c["attr"] for c in cases if c["attr"]])
    aggregate.aggregate(out / "eval_dataset_v2.jsonl", out / "judged", out / "runs", out / "attribution.jsonl", out / "results.json", n_boot=50)
    (out / "gate_tierA.json").write_text((FIX / "gate_tierA_real.json").read_text(encoding="utf-8"), encoding="utf-8")
    return out


def test_pages_consume_real_producer_output(tmp_path):
    out = _real_files(tmp_path)
    ds, ev, rs = (_read(p) for p in report.build_all(out, tmp_path / "docs"))
    assert "예시 데이터입니다" not in ev and "예시 데이터입니다" not in rs
    assert "<script>alert(1)</script>" not in ev and "&lt;script&gt;alert(1)&lt;/script&gt;" in ev
    assert "미보정" in rs and "문서 군집 부트스트랩" in rs
    assert ev.count('role="tabpanel"') >= 5 and "F0" in ev
    assert "채점" in ev


def test_real_gate_tierA_json_is_rendered(tmp_path):
    out = _real_files(tmp_path)
    ev = _read(report.build_all(out, tmp_path / "docs")[1])
    real = json.loads((FIX / "gate_tierA_real.json").read_text(encoding="utf-8"))["systems"]
    assert ev.count("정의 보기") == len(real["v2"])                         # one row per metric key (17)
    assert "생성 42, 승인 0, 읽기 경로 없음" in ev                           # dict values summarised
    assert "쌍 최소" in ev and "실제 <code>gate_tierA.json</code> 값입니다" in ev
    assert "≥ 0.99" in ev and "<th>v1</th><th>v2</th>" in ev


def test_system_columns_follow_the_data(tmp_path):
    out = _real_files(tmp_path)
    res = json.loads(_read(out / "results.json"))
    res["systems"]["company"] = json.loads(json.dumps(res["systems"]["rag"]))
    (out / "results.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    rs = _read(report.build_all(out, tmp_path / "docs")[2])
    head = re.search(r"<thead><tr><th>Offline</th>(.*?)</tr></thead>", rs).group(1)
    assert re.findall(r"<th>(\w+)</th>", head) == ["v1", "v2", "rag", "company"]


def test_delta_interval_from_transition_lists():
    res = {"systems": {"v2": {"offline": {"n": 100}}, "rag": {"offline": {"n": 100}}}, "delta": {"offline": {"v2_minus_rag": 0.20}},
           "transitions": {"offline": {"v2_vs_rag": {"0_to_1": ["a"] * 30, "1_to_0": ["b"] * 10}}}}
    v, lo, hi, (b, c) = report.paired_interval(res, "offline", "v2_minus_rag")
    assert (v, b, c) == (0.20, 30, 10) and 0.08 < lo < 0.09 and 0.31 < hi < 0.32     # se = sqrt(40 - 400/100)/100 = 0.06
    assert report.paired_interval({"systems": {}, "delta": {"offline": {"v2_minus_rag": None}}}, "offline", "v2_minus_rag") is None


def test_manifest_and_qc_log_shapes_from_qc_py(tmp_path):
    """Files exactly as run_qc() writes them: manifest is a one-element list serialised on one line; reasons are free text."""
    out = tmp_path / "eval2"
    recs = report_demo.dataset_records()
    _wl(out / "eval_dataset_v2.jsonl", recs)
    _wl(out / "qc_log.jsonl", report_demo.qc_rows())
    man = report_demo.manifest()
    (out / "dataset_manifest.json").write_text(json.dumps(man, ensure_ascii=False) + "\n", encoding="utf-8")
    ds = _read(report.build_all(out, tmp_path / "docs")[0])
    assert "예시 데이터입니다" not in ds
    assert "G1 두 검증자의 답이 정답 너깃과 일치하지 않음" in ds and "문서·유형 쿼터 밖이라 뽑히지 않음" in ds
    assert "형식 검사 통과" in ds and "G2 진단 완료" in ds
    drops = report._drop_reasons(report_demo.qc_rows())
    assert sum(drops.values()) == man["candidates"] - 100


def test_cell_accepts_aggregate_blocks_floats_and_dicts():
    assert report.cell(0.5)["value"] == 0.5 and report.cell(0.5)["lo"] is None
    c = report.cell({"accuracy": 0.5, "wilson": [0.4, 0.6], "n": 100})
    assert (c["value"], c["lo"], c["hi"]) == (0.5, 0.4, 0.6)
    c = report.cell({"value": 0.5, "n": 100})
    assert 0.40 < c["lo"] < 0.41 and 0.59 < c["hi"] < 0.60
    assert report.cell(None) is None


def test_attribution_stack_skips_pass_and_ungraded_is_noted(tmp_path):
    h = report._attr(report_demo.results())
    assert "PASS" not in h and "<i style=\"--p:" in h


def test_quotes_are_prettified_and_long_ones_fold():
    h = report._quote("가 | 나 | 다<br>라" + "x" * 200)
    assert "<details" in h and "&lt;br" not in h and "│" not in h
    assert "<details" not in report._quote("짧은 인용<br>둘째 줄") and "&lt;br" not in report._quote("짧은 인용<br>둘째 줄")


def test_headline_says_same_when_gap_rounds_to_zero():
    res = {"systems": {"v2": {"offline": {"n": 100}}, "rag": {"offline": {"n": 100}}},
           "delta": {"offline": {"v2_minus_rag": 0.0}}, "transitions": {"offline": {"v2_vs_rag": {"0_to_1": ["a"] * 5, "1_to_0": ["b"] * 5}}}}
    h = report._headline(res)
    assert "rag와 같습니다" in h and "0%p" not in h
