import json
from pathlib import Path
import sqlite3

import pytest

from kms.v2.retrieve import BUDGET, retrieve


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.executescript(Path("kms/schema.sql").read_text())
    for doc in ("A", "B"):
        conn.execute("INSERT INTO document(doc_id,title,filename,path,doc_type,sha256,page_count) "
                     "VALUES (?, 'policy','a','a','manual','abc',5)", (doc,))
    yield conn
    conn.close()


def insert(db, page, seq, text, doc="A"):
    cid = f"{doc}:{page}:{seq}"
    db.execute("INSERT INTO chunk VALUES (?,?,?,?,?,?,?,?,?,?)",
               (cid, doc, page, seq, "paragraph", json.dumps(["인사"]), text, 0, len(text), "text"))
    db.execute("INSERT INTO chunk_fts VALUES (?,?)", (cid, text))


def test_context_is_not_quoted_or_merged(db):
    insert(db, 1, 1, "자격")
    insert(db, 1, 2, "육아휴직")
    insert(db, 1, 3, "단, 6개월 이상")
    insert(db, 1, 3, "다른 문서", "B")
    insert(db, 2, 3, "다른 쪽")
    rows = retrieve(db, "육아휴직은?", k=1)
    assert [r["chunk_id"] for r in rows] == ["A:1:2", "A:1:1", "A:1:3"]
    assert rows[0]["quote"] == "육아휴직"
    assert "인사" in rows[0]["text"]
    assert rows[-1]["quote"] == "단, 6개월 이상"


def test_weight_and_dedup(db):
    insert(db, 1, 1, "HTS MTS " * 40)
    insert(db, 1, 2, "온라인 신청 불가")
    insert(db, 1, 3, "온라인")
    rows = retrieve(db, "온라인(HTS/MTS) 신청")
    assert rows[0]["chunk_id"] == "A:1:2"
    assert len(rows) == len({r["chunk_id"] for r in rows}) == 3
    assert retrieve(db, "신청", k=0) == []
    assert retrieve(db, '!!! " *') == []


def test_procedure_search_requires_sequential_steps(db):
    insert(db, 1, 1, "휴직 절차")
    insert(db, 1, 2, "(1) 서류 작성")
    insert(db, 2, 1, "(2) 제출")
    insert(db, 2, 2, "(3) 타 문서", "B")
    insert(db, 3, 1, "(5) 별개 항목")
    rows = retrieve(db, "휴직 절차", k=1)
    assert [r["role"] for r in rows] == ["hit", "neighbor", "step"]
    assert rows[-1]["quote"] == "(2) 제출"
    assert len(retrieve(db, "휴직", k=1)) == 2


def test_limit_includes_context(db):
    for seq in range(1, 12):
        insert(db, 1, seq, "근속연수 " + "가" * 900)
    rows = retrieve(db, "근속연수")
    assert 0 < sum(len(r["text"]) for r in rows) <= BUDGET
