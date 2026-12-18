"""Create a synthetic KMS database with provenance, routing, and QA examples."""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

_SCHEMA = Path(__file__).resolve().parents[2] / "kms" / "schema.sql"
_QUOTE = "정규장 종료 시각은 15:30입니다."
_CONFLICT = "정규장 종료 시각은 15:40입니다."


def make_fixture(path: Path, *, extra_entities: int = 0) -> Path:
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(_SCHEMA.read_text(encoding="utf-8"))
        _documents(db)
        db.executemany(
            """INSERT INTO onto_class(class_id, label_ko, parent_id, definition, rigidity)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("Market", "시장", None, "거래 상품을 매매하는 시장.", "rigid"),
                ("Exchange", "거래소", "Market", "시장 거래를 운영하는 거래소.", "rigid"),
                ("Session", "거래 세션", None, "거래가 가능한 일정 시간 구간.", "non-rigid"),
            ],
        )
        db.executemany(
            "INSERT INTO onto_property(prop_id,label_ko,kind,domain,range,functional) VALUES(?,?,?,?,?,?)",
            [
                ("hasSession", "거래 세션", "object", "Exchange", "Session", 0),
                ("endTime", "종료 시각", "datatype", "Session", "xsd:time", 1),
            ],
        )
        db.executemany(
            "INSERT INTO entity(entity_id,label,class_id,description) VALUES(?,?,?,?)",
            [
                ("Exchange:krx", "한국거래소", "Exchange", "국내 금융상품 거래소."),
                ("Session:regular", "정규장", "Session", "일반 매매 시간대."),
                ("Session:after", "시간외시장", "Session", None),
            ],
        )
        db.execute("INSERT INTO entity_alias VALUES('KRX','Exchange:krx')")
        db.execute("INSERT INTO unresolved_alias VALUES('해외거래소 A','Exchange','D06:p001:001','동명이의 후보')")
        _claims(db)
        _operations(db)
        if extra_entities:
            db.executemany(
                "INSERT INTO entity(entity_id,label,class_id) VALUES(?,?,'Session')",
                [(f"Session:extra-{i:04d}", f"시범 세션 {i:04d}") for i in range(extra_entities)],
            )
            db.executemany(
                """INSERT INTO claim(claim_id,subject_id,prop_id,object_id,route)
                   VALUES(?,'Exchange:krx','hasSession',?,'NEW')""",
                [(f"C-extra-{i:04d}", f"Session:extra-{i:04d}") for i in range(extra_entities)],
            )
            db.execute(
                """INSERT INTO claim_provenance
                   SELECT claim_id, 'D01:p001:001', 'D01', 'PRIMARY', quote, span_start, span_end, 1, 'fixture'
                   FROM claim CROSS JOIN (
                       SELECT quote, span_start, span_end FROM claim_provenance
                       WHERE claim_id='C-session'
                   ) WHERE claim_id GLOB 'C-extra-*'"""
            )
    return path


def _documents(db: sqlite3.Connection) -> None:
    titles = [
        "국내주식 매매제도", "대체거래소 거래 안내", "주문 유형과 매매 조건", "위탁 수수료 안내", "호가와 가격제한",
        "해외주식 거래 제도", "온라인 서비스 인증", "국내주식 업무 매뉴얼", "투자상품 업무 매뉴얼", "해외주식 운영 매뉴얼",
    ]
    for i, title in enumerate(titles, start=1):
        doc_id = f"D{i:02d}"
        filename = f"{i:02d} {title}.pdf"
        db.execute(
            """INSERT INTO document(doc_id,title,filename,path,doc_type,topic,sha256,page_count)
               VALUES(?,?,?,?,?,?,?,?)""",
            (doc_id, title, filename, "/synthetic/" + filename,
             "교육자료" if i < 8 else "업무매뉴얼", "주식 거래" if i != 7 else "온라인 서비스", f"{i:064x}", 18 + i),
        )
        statement = _CONFLICT if i == 9 else _QUOTE
        for seq in range(1, (24 if i == 1 else 2) + 1):
            page = (seq + 1) // 2
            source = "ocr" if i in (9, 10) else "text"
            prefix = "📄 거래 규정\n"
            text = prefix + statement + "\n단, 거래소 공지에 따라 변경될 수 있습니다."
            if seq > 1:
                text = f"{title} · 검토 항목 {seq:02d}\n" + text
            chunk_id = f"{doc_id}:p{page:03d}:{seq:03d}"
            offset = 200 * seq
            db.execute(
                """INSERT INTO chunk(chunk_id,doc_id,page,seq,kind,section_path,text,char_start,char_end,source)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (chunk_id, doc_id, page, seq, "ocr" if source == "ocr" else "paragraph",
                 json.dumps(["업무 규정", "거래 시간"], ensure_ascii=False), text, offset, offset + len(text), source),
            )
            db.execute("INSERT INTO chunk_fts(chunk_id,text) VALUES(?,?)", (chunk_id, text))


def _claims(db: sqlite3.Connection) -> None:
    db.execute(
        """INSERT INTO claim(claim_id,subject_id,prop_id,object_id,route)
           VALUES('C-session','Exchange:krx','hasSession','Session:regular','NEW')"""
    )
    db.execute(
        """INSERT INTO claim(claim_id,subject_id,prop_id,value_text,scope,condition_text,
                             has_unmodeled_condition,route,independent_sources)
           VALUES('C-close','Session:regular','endTime','15:30','정규장','단, 거래소 공지에 따라 변경될 수 있습니다.',
                   1,'NEW',2)"""
    )
    for doc_id, claim_id, role, quote in [
        ("D01", "C-close", "PRIMARY", _QUOTE),
        ("D08", "C-close", "CORROBORATION", _QUOTE),
        ("D01", "C-session", "PRIMARY", "거래 규정"),
    ]:
        chunk_id = doc_id + ":p001:001"
        text, offset = db.execute("SELECT text,char_start FROM chunk WHERE chunk_id=?", (chunk_id,)).fetchone()
        start = offset + text.index(quote)
        db.execute("INSERT INTO claim_provenance VALUES(?,?,?,?,?,?,?,1,'fixture')",
                   (claim_id, chunk_id, doc_id, role, quote, start, start + len(quote)))
    candidate = {
        "subject": {"label": "정규장", "class_id": "Session"}, "prop_id": "endTime", "value_text": "15:40",
        "evidence": {"chunk_id": "D09:p001:001", "quote": _CONFLICT},
    }
    db.execute("INSERT INTO conflict_queue(existing_claim_id,incoming_json,reason) VALUES('C-close',?,'동일 범위의 종료 시각 불일치')",
               (json.dumps(candidate, ensure_ascii=False),))
    candidate["value_text"] = "15:45"
    db.execute("INSERT INTO rejected_claim(incoming_json,reason) VALUES(?,'FAIL_VALUE_NOT_IN_QUOTE')",
               (json.dumps(candidate, ensure_ascii=False),))
    db.execute(
        """INSERT INTO coverage_statement(owner_id,prop_id,scope,is_exhaustive,evidence_chunk_id)
           VALUES('Exchange:krx','hasSession','정규장',1,'D01:p001:001')"""
    )


def _operations(db: sqlite3.Connection) -> None:
    db.execute("CREATE VIEW v_sessions AS SELECT label,entity_id FROM entity WHERE class_id='Session'")
    for stage, stats in [
        ("3.extract", {"chunks": 42, "candidates": 6}),
        ("5.gatekeeper", {"NEW": 2, "CORROBORATION": 1, "CONFLICT": 1, "IDEMPOTENT_REPLAY": 1,
                          "REJECT:FAIL_VALUE_NOT_IN_QUOTE": 1}),
    ]:
        db.execute("INSERT INTO pipeline_run(stage,status,stats_json) VALUES(?,'OK',?)",
                   (stage, json.dumps(stats)))
    citations = [{"doc_id": "D01", "doc_title": "국내주식 매매제도", "page": 1,
                  "chunk_id": "D01:p001:001", "quote": _QUOTE, "claim_id": "C-close"}]
    db.execute(
        """INSERT INTO qa_log(question,tier,sql,answer,citations_json,trace_json)
           VALUES(?,?,?,?,?,?)""",
        ("정규장은 몇 시에 종료하나요?", "T1-facts", "SELECT value_text FROM claim WHERE claim_id='C-close'",
         "정규장은 15:30에 종료합니다.", json.dumps(citations, ensure_ascii=False), '{"status":"OK"}'),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--extra-entities", type=int, default=0)
    args = parser.parse_args()
    if args.path.exists():
        parser.error("a new database path is required")
    make_fixture(args.path, extra_entities=args.extra_entities)
