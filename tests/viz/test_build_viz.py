import json
import sqlite3
from contextlib import closing
from html.parser import HTMLParser

import pytest

from fixture_db import make_fixture
from viz.build_viz import build_viz


class SnapshotParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.payload = []
        self.in_snapshot = False
        self.external_resources = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "script" and fields.get("id") == "snapshot":
            self.in_snapshot = True
        for attribute in ("src", "href"):
            value = fields.get(attribute, "")
            if value.startswith(("http:", "https:", "//")):
                self.external_resources.append(value)

    def handle_data(self, data):
        if self.in_snapshot:
            self.payload.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_snapshot = False


def parse_snapshot(path):
    parser = SnapshotParser()
    parser.feed(path.read_text(encoding="utf-8"))
    assert not parser.external_resources
    return json.loads("".join(parser.payload))


def test_snapshot_embeds_contract_and_external_reports(tmp_path):
    db = make_fixture(tmp_path / "fixture.db")
    quality = {"shacl": {"conforms": True}}
    evaluation = {"summary": {"total": 1, "passed": 1}}
    out = tmp_path / "out" / "viz"

    assert build_viz(db, out, quality, evaluation) == [out / "index.html"]
    snapshot = parse_snapshot(out / "index.html")
    tables = snapshot["tables"]
    assert snapshot["quality"] == quality
    assert snapshot["evaluation"] == evaluation
    assert tables["document"]["count"] == 10
    assert tables["claim_provenance"]["rows"][2]["verified"] == 1
    assert tables["v_sessions"]["type"] == "view"
    assert tables["document"]["foreignKeys"] == []
    assert {key["table"] for key in tables["claim"]["foreignKeys"]} == {"entity", "onto_property"}
    assert "chunk_fts" in tables
    assert "chunk_fts_data" not in tables


def test_snapshot_keeps_provenance_and_bounds_large_view(tmp_path):
    db = make_fixture(tmp_path / "large.db", extra_entities=1_200)
    out = tmp_path / "viz"
    [html] = build_viz(db, out)
    tables = parse_snapshot(html)["tables"]
    assert len(tables["entity"]["rows"]) == 1_203
    assert len(tables["claim_provenance"]["rows"]) == 1_203
    assert len(tables["v_sessions"]["rows"]) == 1_000
    assert tables["v_sessions"]["count"] == 1_202


def test_empty_database_can_replace_output(tmp_path):
    db = tmp_path / "empty.db"
    with closing(sqlite3.connect(db)):
        pass
    out = tmp_path / "viz"

    [html] = build_viz(db, out)
    assert parse_snapshot(html) == {"tables": {}, "quality": None, "evaluation": None}
    [replaced] = build_viz(db, out, quality={"note": "empty"})
    assert html == replaced
    assert parse_snapshot(replaced)["quality"] == {"note": "empty"}
    assert list(out.iterdir()) == [html]


def test_payload_preserves_markup_as_data(tmp_path):
    db = tmp_path / "text & #.db"
    title = "한글 🧾 </script> <원문> <!-- SCRIPT -->"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute('CREATE TABLE "테이블 이름"(title TEXT, binary BLOB)')
        conn.execute('INSERT INTO "테이블 이름" VALUES (?,?)', (title, b"\x00\xff"))
    before = db.read_bytes()

    [html] = build_viz(db, tmp_path / "viz")

    assert parse_snapshot(html)["tables"]["테이블 이름"]["rows"] == [{"title": title, "binary": "0x00ff"}]
    assert db.read_bytes() == before


def test_missing_database_does_not_publish_output(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        build_viz(tmp_path / "missing.db", tmp_path / "viz")
    assert not (tmp_path / "viz").exists()
