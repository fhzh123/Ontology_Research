"""Domain-neutral offline rule extractor (HR fixtures). Owner: Engineer_6."""
import re
from pathlib import Path

import pytest

from kms.models import Chunk
from kms.v2 import rules
from kms.v2.rules import (
    CONDITION,
    PROCEDURE,
    QUANTITY,
    SCHEDULE,
    STEP,
    UPPER,
    extract_by_rules,
)

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _nums(s: str) -> set[float]:
    return {float(m.replace(",", "")) for m in _NUM.findall(s or "")}


def _chunk(text, *, kind="paragraph", section=None, doc="HR", page=1, seq=1):
    return Chunk(
        chunk_id=f"{doc}:p{page:03d}:{seq:03d}",
        doc_id=doc, page=page, seq=seq, kind=kind,
        section_path=list(section or []),
        text=text, char_start=0, char_end=len(text),
    )


@pytest.fixture(autouse=True)
def _reset_rule_state():
    rules._DOC_SLOTS.clear()
    rules._HEADER_MEMORY.clear()
    yield
    rules._DOC_SLOTS.clear()
    rules._HEADER_MEMORY.clear()


def _check(chunk, result):
    for c in result.claims:
        assert c.evidence.quote in chunk.text
        assert c.evidence.chunk_id == chunk.chunk_id
        assert c.extractor == "rule"
        assert c.subject.class_id in UPPER
        if c.object:
            assert c.object.class_id in UPPER
            assert c.value_text is None and c.value_num is None
        need = set()
        if c.value_num is not None:
            need.add(float(c.value_num))
        if c.value_text:
            need |= _nums(c.value_text)
        assert need <= _nums(c.evidence.quote), (c.prop_id, c.value_text, c.evidence.quote)
    return result


def test_hr_annual_leave_quantity_and_condition():
    text = "근속 1년 이상 직원은 연차 15일을 부여한다"
    ch = _chunk(text, doc="HR01")
    r = _check(ch, extract_by_rules(ch))
    days = [c for c in r.claims if c.subject.class_id == QUANTITY and c.value_num == 15 and c.unit == "일"]
    assert len(days) == 1 and days[0].subject.label == "연차"
    assert "15" in days[0].evidence.quote
    assert days[0].condition_text and "근속" in days[0].condition_text and "이상" in days[0].condition_text
    years = [c for c in r.claims if c.value_num == 1 and c.unit == "년"]
    assert years and years[0].subject.label == "근속" and years[0].subject.class_id == QUANTITY
    assert any(c.subject.class_id == CONDITION and "근속" in c.subject.label and "이상" in c.subject.label for c in r.claims)
    assert any(
        c.prop_id == "hasCondition" and c.subject.label == "연차" and c.object and c.object.class_id == CONDITION
        for c in r.claims
    )
    assert any(
        c.prop_id == "hasQuantity" and c.subject.class_id == CONDITION and c.object and c.object.label == "근속"
        for c in r.claims
    )


def test_schedule_range_and_single_clock():
    text = "근무시간은 09:00~18:00이다"
    ch = _chunk(text, doc="HR02")
    r = _check(ch, extract_by_rules(ch))
    start = next(c for c in r.claims if c.prop_id == "startTime")
    end = next(c for c in r.claims if c.prop_id == "endTime")
    assert start.subject.class_id == SCHEDULE and start.subject.label == "근무시간"
    assert start.value_text == "09:00" and end.value_text == "18:00" and end.subject.label == "근무시간"
    assert "09:00" in start.evidence.quote and "18:00" in start.evidence.quote

    one = _chunk("출근시각은 09:00이다", doc="HR02b")
    r1 = _check(one, extract_by_rules(one))
    clock = next(c for c in r1.claims if c.prop_id == "startTime")
    assert clock.subject.label == "출근시각" and clock.value_text == "09:00"


def test_overnight_and_from_until():
    ch = _chunk("야간근무 22:00~익일 06:00", doc="HR03")
    r = _check(ch, extract_by_rules(ch))
    end = next(c for c in r.claims if c.prop_id == "endTime")
    assert end.subject.label == "야간근무" and end.value_text == "06:00" and end.condition_text == "익일"
    ch2 = _chunk("09:00부터 18:00까지 근무한다", doc="HR03b")
    r2 = _check(ch2, extract_by_rules(ch2))
    assert {c.value_text for c in r2.claims if c.prop_id in ("startTime", "endTime")} == {"09:00", "18:00"}


def test_percent_money_count_and_durations():
    ch = _chunk("상여 100%를 연 2회, 50,000원을 지급한다", doc="HR04")
    r = _check(ch, extract_by_rules(ch))
    got = {(c.value_num, c.unit, c.subject.class_id) for c in r.claims if c.prop_id == "value"}
    assert (100, "%", QUANTITY) in got
    assert (2, "회", QUANTITY) in got
    assert (50000, "원", QUANTITY) in got
    assert any(c.subject.label == "상여" and c.unit == "%" for c in r.claims)

    ch2 = _chunk("수습기간은 3개월이고 기본급은 300만원이다", doc="HR04b")
    r2 = _check(ch2, extract_by_rules(ch2))
    assert any(c.value_num == 3 and c.unit == "개월" and c.subject.label == "수습기간" for c in r2.claims)
    assert any(c.value_num == 300 and c.unit == "만원" and c.subject.label == "기본급" for c in r2.claims)

    ch3 = _chunk("주 40시간을 근무한다", doc="HR04c")
    r3 = _check(ch3, extract_by_rules(ch3))
    assert any(c.value_num == 40 and c.unit == "시간" for c in r3.claims)


def test_calendar_year_and_month_day_are_not_durations():
    ch = _chunk("본 규정은 2024년 시행한다", doc="HR05")
    r = _check(ch, extract_by_rules(ch))
    assert not any(c.unit == "년" and c.value_num == 2024 for c in r.claims)
    ch2 = _chunk("시행일은 1월 15일이다", doc="HR05b")
    r2 = _check(ch2, extract_by_rules(ch2))
    assert not any(c.unit == "일" and c.value_num == 15 for c in r2.claims)


def test_steps_circled_and_numeric_without_doc_whitelist():
    text = "1. 신청서를 작성한다\n② 팀장 승인을 받는다\n"
    ch = _chunk(text, doc="HR06", section=["연차 신청"])
    r = _check(ch, extract_by_rules(ch))
    orders = [c for c in r.claims if c.prop_id == "stepOrder"]
    assert len(orders) == 1 and orders[0].value_num == 1 and orders[0].subject.class_id == STEP
    assert "1" in orders[0].evidence.quote
    bodies = [c.value_text or "" for c in r.claims if c.prop_id == "description" and c.subject.class_id == STEP]
    assert any("신청서" in b for b in bodies) and any("팀장" in b for b in bodies)
    assert any(
        c.prop_id == "hasStep" and c.subject.class_id == PROCEDURE and c.object and c.object.class_id == STEP
        for c in r.claims
    )
    assert r.part_of
    circled = [c for c in r.claims if c.subject.label.endswith("2단계")]
    assert circled and all(c.value_num is None for c in circled)


def test_key_value_field_quantity_and_restriction():
    ch = _chunk("담당부서: 인사팀", doc="HR07")
    desc = next(c for c in _check(ch, extract_by_rules(ch)).claims if c.prop_id == "description")
    assert desc.subject.class_id == PROCEDURE and desc.subject.label == "담당부서" and desc.value_text == "인사팀"

    ch2 = _chunk("비고: 수습기간은 제외", doc="HR07b")
    note = next(c for c in _check(ch2, extract_by_rules(ch2)).claims if c.prop_id == "description")
    assert note.subject.class_id == CONDITION and "제외" in (note.value_text or "")

    ch3 = _chunk("급여일: 매월 25일", doc="HR07c")
    qty = next(c for c in _check(ch3, extract_by_rules(ch3)).claims if c.prop_id == "value")
    assert qty.subject.class_id == QUANTITY and qty.subject.label == "급여일"
    assert qty.value_num == 25 and qty.unit == "일"


def test_caveat_attaches_to_previous_claim():
    ch = _chunk("근속 직원에게 연차 15일을 부여한다\n단, 수습기간은 제외한다\n", doc="HR08")
    r = _check(ch, extract_by_rules(ch))
    qty = next(c for c in r.claims if c.value_num == 15)
    assert qty.condition_text and "단" in qty.condition_text and "수습" in qty.condition_text
    assert any(c.subject.class_id == CONDITION and "수습" in c.subject.label for c in r.claims)

    ch2 = _chunk("연차 15일을 부여한다\n※ 수습기간은 제외\n", doc="HR08b")
    r2 = _check(ch2, extract_by_rules(ch2))
    qty2 = next(c for c in r2.claims if c.value_num == 15)
    assert qty2.condition_text and "※" in qty2.condition_text and "수습" in qty2.condition_text


def test_table_rows_scopes_and_schedule_columns():
    ch = _chunk("| 항목 | 일수 |\n| --- | --- |\n| 연차 | 15일 |\n| 경조 | 5일 |\n", kind="table", doc="HR09")
    r = _check(ch, extract_by_rules(ch))
    vals = {(c.subject.label, c.value_num, c.unit, c.scope) for c in r.claims if c.prop_id == "value"}
    assert ("연차", 15, "일", "일수") in vals
    assert ("경조", 5, "일", "일수") in vals

    ch2 = _chunk("| 구분 | 일수 |\n| --- | --- |\n| 연차 | 15일 |\n| 연차 | 20일 |\n", kind="table", doc="HR09b")
    rows = [c for c in _check(ch2, extract_by_rules(ch2)).claims if c.prop_id == "value"]
    assert {c.value_num for c in rows} == {15, 20}
    assert len({c.scope for c in rows}) == 2

    ch3 = _chunk("| 구분 | 시작 | 종료 |\n| --- | --- | --- |\n| 정규 | 09:00 | 18:00 |\n", kind="table", doc="HR10")
    got = {(c.prop_id, c.value_text, c.scope, c.subject.label) for c in _check(ch3, extract_by_rules(ch3)).claims}
    assert ("startTime", "09:00", "시작", "정규") in got
    assert ("endTime", "18:00", "종료", "정규") in got


def test_securities_words_are_not_a_vocabulary():
    ch = _chunk("지정가와 시장가만 가능하며 증권거래세 0.18%이다", doc="D99")
    r = _check(ch, extract_by_rules(ch))
    assert any(c.unit == "%" and c.value_num == pytest.approx(0.18) and c.subject.class_id == QUANTITY for c in r.claims)
    assert all(c.prop_id != "allowsOrderType" for c in r.claims)
    assert all(c.subject.class_id not in {"Tax", "OrderType", "Market", "Exchange"} for c in r.claims)
    src = Path(rules.__file__).read_text()
    assert not re.search(r"^\s*(?:from|import)\s+kms\.v1", src, re.M)
    for banned in ("DOC_MARKET", "ORDER_TOKENS", "TAX_WORDS", "증권거래세", "지정가"):
        assert banned not in src


def test_plain_and_example_lines_yield_nothing():
    assert _check(_chunk("아무 내용 없음.", doc="HR11"), extract_by_rules(_chunk("아무 내용 없음.", doc="HR11"))).claims == []
    ch = _chunk("예시) 연차 15일을 부여한다", doc="HR12")
    assert _check(ch, extract_by_rules(ch)).claims == []
