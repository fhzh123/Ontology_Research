import json
import re

import pytest

from viz.build_compare import build


def _write(directory, name, payload):
    (directory / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _embedded(html):
    return json.loads(re.search(r'<script id="comparison-data" type="application/json">(.*?)</script>',
                                html, re.S).group(1))


def test_build_partial_inputs_and_same_document_copy(tmp_path):
    directory = tmp_path / "compare"
    directory.mkdir()
    docs = tmp_path / "docs" / "v1_v2_comparison.html"
    label = "사내 시스템 </script> <!-- STYLE -->"
    _write(directory, "ontology.json", {"systems": {"v2": {"metrics": {"class_count": 0}}}})
    _write(directory, "qa_v2.json", {"latency_mode": "cold", "systems": {"v2": {"n": 1}}})
    _write(directory, "qa_company.json", {"systems": {"company": {"label": label, "n": 0}}})
    _write(directory, "qa_v1.sample.json", {"systems": {"sample": {"n": 1}}})

    report = build(directory, docs_path=docs)
    actual = report.read_text(encoding="utf-8")
    data = _embedded(actual)

    assert docs.read_bytes() == report.read_bytes()
    assert data["ontology"]["systems"]["v2"]["metrics"]["class_count"] == 0
    assert data["rdb"] == data["qualitative"] == {}
    assert set(data["qa"]["systems"]) == {"v2", "company"}
    assert data["qa"]["systems"]["company"]["label"] == label
    assert data["qa"]["systems"]["v2"]["latency_mode"] == "cold"
    assert actual.count("</script>") == 2
    assert "<script src" not in actual
    assert '<link rel="stylesheet"' not in actual


def test_build_empty_directory_and_regenerate(tmp_path):
    directory = tmp_path / "compare"
    out = build(directory)
    assert _embedded(out.read_text(encoding="utf-8")) == {
        "ontology": {}, "rdb": {}, "qa": {"systems": {}}, "qualitative": {},
    }
    _write(directory, "rdb.json", {"systems": {"v1": {"tables": []}}})
    assert build(directory) == out
    assert _embedded(out.read_text(encoding="utf-8"))["rdb"]["systems"] == {"v1": {"tables": []}}


def test_malformed_json_does_not_replace_existing_report(tmp_path):
    out = build(tmp_path)
    previous = out.read_bytes()
    (tmp_path / "ontology.json").write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="ontology.json"):
        build(tmp_path)

    assert out.read_bytes() == previous
