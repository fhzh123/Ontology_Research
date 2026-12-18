# v2 (domain-neutral): domain wording comes from tbox.domain_hint. Do not import kms.v1 from here.
"""Chunk → ExtractionResult. LLM path (cached) with rule-based offline fallback. Owner: Engineer_1 (v2)."""
from __future__ import annotations

import re

from kms.v2.rules import extract_by_rules
from kms.llm import OfflineCacheMiss, get_llm
from kms.models import Chunk, ExtractionResult, TBox

_SYSTEM = """당신은 {domain} 문서에서 사실(claim)을 추출하는 정보추출기다. 주어진 TBox(클래스/속성)만 사용한다.
규칙:
1. evidence.quote 는 chunk 원문에서 **글자 그대로 복사한 연속 부분문자열**이어야 한다(공백·기호·<br> 포함, 수정 금지). chunk_id 는 입력 chunk_id 를 그대로 쓴다.
2. 수치(value_num)는 반드시 quote 안에 등장해야 한다. 값은 추측·계산하지 말고 문서에 적힌 값만 쓴다. 시각은 HH:MM 으로 value_text 에 쓴다.
3. "단, ~", "※ ~", "다만 ~", "예외 ~" 같은 단서·예외는 condition_text 에 원문으로 넣는다. 값이 적용되는 대상·상황·기간(예: 시장, 직급, 근속 구분)은 짧은 한정어로 scope 에 넣는다.
4. "~만 가능", "다음과 같다(열거)" 처럼 목록이 완결임을 말하면 coverage 에 CoverageCandidate(is_exhaustive=true)로 넣는다.
5. 포함관계(예: B 는 A 의 일부·하위 항목)는 part_of 에 [자식 '{{class_id}}:{{label}}', 부모 '{{class_id}}:{{label}}'] 로 쓴다.
6. subject/object 의 class_id 는 TBox 에 있는 것만. scope 는 짧은 한정어(없으면 빈 문자열).
7. 표는 행 단위로: 열 헤더·첫 열(행 라벨)이 주체/속성/한정어를 정한다. 같은 표의 다른 행·열 값을 섞지 않는다.
8. object 속성(hasQuantity·hasSchedule 등)의 클레임에는 value_text/value_num/unit 을 넣지 않는다. 수치·일정은 object 엔티티(Quantity·Schedule 계열)를 두고 그 엔티티의 value/unit, startTime/endTime/duration 클레임으로 따로 낸다(evidence 동일).
9. 근거 없는 사실은 만들지 않는다. 추출할 것이 없으면 빈 목록."""

_DEFAULT_DOMAIN = "업무 규정·매뉴얼"


def _system_prompt(tbox: TBox) -> str:
    hint = (getattr(tbox, "domain_hint", "") or "").strip()
    return _SYSTEM.format(domain=hint or _DEFAULT_DOMAIN)


def _tbox_prompt(tbox: TBox) -> str:
    cl = "\n".join(f"- {c.class_id} ({c.label_ko})" + (f" ⊂ {c.parent_id}" if c.parent_id else "") for c in tbox.classes)
    pr = "\n".join(f"- {p.prop_id}: {p.domain} → {p.range}" + (" [functional]" if p.functional else "") for p in tbox.properties)
    return f"## 클래스\n{cl}\n## 속성\n{pr}"


def _repair_quote(quote: str, text: str) -> str | None:
    """Exact slice of `text` equal to `quote` modulo whitespace, else None."""
    if quote in text:
        return quote
    toks = quote.split()
    if not toks:
        return None
    pat = r"\s*".join(re.escape(t) for t in toks)
    m = re.search(pat, text)
    return m.group(0) if m else None


def _llm_extract(chunk: Chunk, tbox: TBox, llm) -> ExtractionResult:
    user = f"chunk_id: {chunk.chunk_id}\nkind: {chunk.kind}\nsection: {' > '.join(chunk.section_path)}\n---\n{chunk.text}"
    res = llm.complete_json(f"{_system_prompt(tbox)}\n\n{_tbox_prompt(tbox)}", user, ExtractionResult)
    tag = f"llm:{llm.s.model}"
    for c in res.claims:
        c.extractor = tag
        c.evidence.chunk_id = chunk.chunk_id
        fixed = _repair_quote(c.evidence.quote, chunk.text)
        if fixed:
            c.evidence.quote = fixed
    for cv in res.coverage:
        cv.evidence.chunk_id = chunk.chunk_id
        fixed = _repair_quote(cv.evidence.quote, chunk.text)
        if fixed:
            cv.evidence.quote = fixed
    return res


def extract_chunk(chunk: Chunk, tbox: TBox) -> ExtractionResult:
    llm = get_llm()
    # headings carry no facts on their own; they reach the LLM as section_path context of body chunks
    if not llm.offline and chunk.kind != "heading" and len(chunk.text.strip()) >= 12:
        try:
            return _llm_extract(chunk, tbox, llm)
        except (OfflineCacheMiss, ValueError):
            pass
    return extract_by_rules(chunk, tbox)
