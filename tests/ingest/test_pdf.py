from pathlib import Path

import pytest

from kms.ingest.pdf import read_pdf, SEPARATOR

ROOT = Path("/Users/selectstar/Github/Ontology_Research")


@pytest.mark.parametrize("number", range(1, 11))
def test_corpus(number):
    parsed = read_pdf(next(ROOT.glob(f"{number}.*pdf")))
    doc, chunks = parsed.document, parsed.chunks
    assert doc.doc_id == f"D{number:02d}"
    assert len(parsed.full_text.split(SEPARATOR)) == doc.page_count
    for c in chunks:
        assert parsed.full_text[c.char_start:c.char_end] == c.text
        assert 0 < len(c.text) <= 1200
        assert parsed.full_text[:c.char_start].count(SEPARATOR) == c.page - 1
    tables = sum(c.kind == "table" for c in chunks)
    print(doc.doc_id, doc.page_count, len(chunks), tables, parsed.needs_ocr, flush=True)
    if number == 1:
        assert (doc.doc_type, doc.topic) == ("교육자료", "매매제도(KRX)")
    if number == 5:
        assert any("---|" in c.text for c in chunks if c.kind == "table")
    if number == 9:
        assert parsed.needs_ocr == list(range(1, 23))
        assert not chunks
