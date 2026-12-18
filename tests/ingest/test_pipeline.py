from pathlib import Path
import sqlite3

import pymupdf
import pytest

from kms.ingest import pdf
from kms.ingest.pipeline import ingest_all


def write(path, text):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 60), text)
        doc.save(path)


def test_replace_and_rollback(tmp_path):
    db = sqlite3.connect(":memory:")
    db.executescript(Path("kms/schema.sql").read_text())
    path = tmp_path / "1. 교육자료_topic.pdf"
    write(path, "first search")
    assert ingest_all(tmp_path, db)["D01"]["chunks"] == 1
    assert ingest_all(tmp_path, db)["D01"]["skipped"]
    write(path, "second search")
    ingest_all(tmp_path, db)
    write(path, "third search")
    (tmp_path / "2. broken.pdf").write_bytes(b"broken")
    with pytest.raises(pymupdf.FileDataError):
        ingest_all(tmp_path, db)
    assert db.execute("SELECT text FROM chunk").fetchall() == [("second search",)]
    assert db.execute("SELECT text FROM chunk_fts").fetchall() == [("second search",)]
    assert db.execute("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH 'second'").fetchone()[0] == 1
    assert db.execute("SELECT status FROM pipeline_run ORDER BY run_id").fetchall() == [
        ("ok",), ("ok",), ("ok",), ("failed",)]


def test_scan(tmp_path, monkeypatch):
    path = tmp_path / "9. 업무매뉴얼_scan.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(page.rect, stream=page.get_pixmap().tobytes("png"))
        doc.save(path)

    class Client:
        result = ""

        def ocr_image(self, png, hint):
            assert png.startswith(b"\x89PNG")
            if not self.result:
                raise pdf.OfflineCacheMiss()
            return self.result

    client = Client()
    monkeypatch.setattr(pdf, "get_llm", lambda: client)
    assert pdf.read_pdf(path, ocr=True).needs_ocr == [1]
    client.result = "문장입니다. " * 400
    parsed = pdf.read_pdf(path, ocr=True)
    assert not parsed.needs_ocr and len(parsed.chunks) > 1
    for c in parsed.chunks:
        assert c.kind == c.source == "ocr"
        assert parsed.full_text[c.char_start:c.char_end] == c.text
