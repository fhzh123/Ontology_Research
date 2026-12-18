# Engineer_6 — v2 offline rules

## 구현
- `kms/v2/rules.py`: 도메인 중립 오프라인 추출. 문서 ID→시장 매핑, 주문유형·세금 단어 목록을 제거했다.
- 남긴 패턴: 시각(`09:00~18:00`, `부터/까지`, 익일), `%`, 금액(원·만원·억원·천원), 기간(일·개월·년·주·시간), 횟수(회·건·차례·번), 번호 단계(`1.` `①`), `항목: 값`, `단`/`다만`/`예외`/`※`.
- 클래스 이름은 E7 `upper.py` 커밋 전까지 `TASKS/V2_BUILD.md` 예시: Quantity, Schedule, ProcedureStep, Condition. `hasStep`의 주체는 Procedure.
- 중립 `항목: 값`(수량·시각이 아닌 값)은 description. 제한(제외·이상 등)이면 Condition, 아니면 Procedure에 올린다. E7이 Term/Object를 정하면 그 이름으로 바꾼다.
- quote는 항상 `chunk.text`의 연속 슬라이스. 시각은 `HH:MM[:SS]`. ①은 quote에 숫자가 없어 stepOrder를 만들지 않는다.
- 같은 문서에서 functional 값(`value`, `startTime`, `endTime`, `stepOrder`)이 다르면 scope에 `#page.seq`를 붙인다(`_DOC_SLOTS`, `_HEADER_MEMORY`).

## 검증
- 인사 규정 문장 `근속 1년 이상 직원은 연차 15일을 부여한다` → Quantity 연차 15일 + 근속 1년, Condition `근속 1년 이상`, hasCondition/hasQuantity.
- `pytest tests` 88 passed (v2/test_rules.py 11개 포함). `kms/v1/`, `out/v1_full/` 무수정.

## 남은 일
- E7 `upper.py` 클래스·속성 id가 예시와 다르면 상수(`QUANTITY` 등)만 맞춘다.
- 빌드 경로에서 Manager가 `extract_by_rules` 결과를 E7 TBox로 게이트에 넣는지 확인(지금 추출기는 TBox를 읽지 않는다).
