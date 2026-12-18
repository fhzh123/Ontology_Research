# v2 구축 작업 (2026-12-18, Manager)

## 목표
v1은 그대로 두고(태그 `v1.0`, 코드 `kms/v1/`), v2를 **별도 패키지 `kms/v2/`**로 만든다. 그 뒤 v1, v2, 사내 자체 시스템 셋을 같은 문항으로 비교한다.

v2의 두 축:
1. **도메인 중립**: 금융 시드 없이 어떤 규정·매뉴얼(인사, 휴가 규정 등)에도 TBox가 나오게 한다.
2. **3초 응답**: `TASKS/V2_PLAN.md`의 "한 번에 모으고, LLM은 한 번" 설계를 쓴다.

사용자 미결정 3건은 권장안으로 진행한다.
- 3초는 **검증까지 끝난 최종 답이 표시되는 시점** 기준이다.
- 모델 기본값은 Sonnet 5.5 thinking OFF다. Haiku와의 A/B는 E5 하네스로 한다.
- 동기 경로에서 LLM 자유 Text-to-SQL은 뺀다. RDB 조회는 결정론 SQL로만 한다.

## 레이아웃 (머지 충돌 0 규칙)

```
kms/v1/      동결. 아무도 수정하지 않는다. v1 빌드는 LLM 실호출 0회(전부 캐시 적중)로 재현되어야 한다.
kms/v2/      v2 전용. 파일 단위로 담당자가 정해져 있다 (아래 표).
kms/versions.py, kms/cli.py   Manager
공용 코어(ingest, store, llm, models, eval, viz, schema.sql)
             기존 소유자 유지. 변경은 **추가만** 허용한다(새 함수·새 인자, 기본값은 v1과 동일).
             v1 동작이나 LLM 캐시 키를 바꾸는 변경은 금지한다.
```

- **청킹·수집은 이번 라운드에 바꾸지 않는다.** 30건 샘플러가 위치로 청크를 고르기 때문에, 청킹이 바뀌면 v1과 v2가 서로 다른 청크로 비교된다.
- 빌드 산출물은 `out/v1/`, `out/v2/`에 버전별로 따로 생긴다. `out/v1_full/`은 v1 전체 빌드 원본(평가 36/58)이니 **절대 건드리지 않는다.**
- 실행 방법: `python -m kms.cli build --reset --limit-chunks 30 --ver v2`, `python -m kms.cli ask "질문" --ver v2`

## v2 공용 인터페이스 (`kms/versions.py`)

```python
induce_tbox(conn) -> TBox
extract_chunk(chunk, tbox) -> ExtractionResult
canonicalize(results, conn) -> list[ExtractionResult]
answer(conn, question, log=True) -> Answer   # Answer.trace에 단계별 ms와 llm_calls를 기록
```

## 담당

| 담당 | 파일 (본인 소유) | 할 일 |
|---|---|---|
| **E7 (Neon High)** | `kms/v2/upper.py`, `kms/v2/tbox.py`, `tests/v2/test_tbox.py` | **도메인 중립 상위 온톨로지 + 코퍼스 기반 TBox 생성.** 아래 [E7] 참고 |
| **E1** | `kms/v2/extractor.py`, `kms/v2/canonical.py`, `kms/v2/packs/`, `tests/v2/test_extract.py` | 추출 프롬프트에서 "증권"을 빼고 도메인 변수(`tbox.domain_hint`)로 바꾼다. 문서 ID 하드코딩을 없앤다. 별칭 사전은 팩으로 분리한다(`packs/securities.py`, 기본은 미사용). 범용 정규화(공백, 괄호, 영문 대소문자)를 넣는다. 엔티티 카드·서브카드(V2_PLAN 4번)를 만든다 |
| **E6 (Grok)** | `kms/v2/rules.py`, `tests/v2/test_rules.py` | 오프라인 규칙 추출기를 범용으로 다시 쓴다. 문서 ID→시장 매핑, 주문유형·세금 단어 목록은 빼고 시간대, %, 금액, 기간(일·개월·년), 횟수, 번호 단계(①, 1.), "항목: 값", "단/※" 단서만 남긴다. 결과는 E7 상위 클래스(Quantity, Schedule, ProcedureStep, Condition)로 낸다. 인사 규정 문장 픽스처로 테스트한다(예: "근속 1년 이상 직원은 연차 15일을 부여한다") |
| **E2** | `kms/v2/evidence.py`, `kms/store/`(추가만), `tests/v2/test_evidence.py` | `collect_evidence(conn, question, budget_chars=8000) -> EvidencePack`. 순서는 facts_for_question(속성 인지 상위 ~10개) → 질문 엔티티의 v_conflict 양쪽 → 관련 v_ 뷰 행이고, claim_id로 중복을 없앤다. 각 항목에는 `eid`, 인용문, doc/page를 붙인다. 목표 0.2초 이내. 먼저 **v1 T2 정답 13문항의 근거가 이 수집기로 잡히는지 오프라인 점검**을 하고 결과를 보고한다 |
| **E3** | `kms/v2/retrieve.py`, `tests/v2/test_retrieve.py` | `retrieve(conn, question, k=8) -> list[dict]`. FTS trigram에 질문 핵심어 가중을 더하고, 같은 쪽의 인접 청크를 붙여 확장한다. 확장한 청크는 chunk_id별로 분리해서 넣는다(V2_PLAN 16번). v1 T3 실패 문항 CQ17/29/40/41의 정답 청크를 확보하는지 점검한다 |
| **E5** | `kms/eval/`(추가만), `tests/eval/` | ① `run_eval`에 문항별 벽시계 ms, p50/p95, 3초 이내 비율, llm_calls 열을 넣는다. ② `kms/eval/compare.py`: `{"v1": fn, "v2": fn, "company": fn}`을 같은 문항으로 돌려 표(JSON + HTML)로 낸다. 사내 시스템은 `HttpAnswerer(url, 요청·응답 필드 매핑)` 어댑터로 붙인다(엔드포인트는 나중에 사용자가 설정). ③ v1 정답 36개 qid를 동결한 회귀 게이트를 만든다 |
| **E8 (Carbon)** | `kms/llm.py`(추가만), `tests/test_llm.py`, `README.md` | `complete_text`/`complete_json`에 `fast=False` 키워드를 추가한다. True면 Anthropic `thinking={"type":"between_tools"}`, SDK 재시도 0, JSON 재시도 0, `timeout` 인자를 쓴다. **fast=False일 때 캐시 키와 요청은 기존과 바이트 단위로 같아야 한다**(테스트로 증명). fast=True면 키에 `"fast"` 부분을 붙인다. README에 `--ver` 사용법과 v1/v2 차이를 적는다 |
| **E4** | `viz/`(추가만) | 쿼터를 먼저 확인한다(10% 미만이면 보고만 하고 중단). viz 상단에 버전 배지를 넣고, v2는 상위 온톨로지 → 도메인 클래스 트리를 보여준다 |
| **Manager** | `kms/v2/router.py`, `kms/versions.py`, `kms/cli.py` | v2 라우터: E2 근거 + E3 청크 → LLM 1회(`fast=True`) → eid 인용 검증 → 실패하면 PARTIAL. 그리고 통합과 30건 테스트 |

### [E7] 상위 온톨로지 + TBox 생성 상세
- `upper.py`: 도메인 중립 상위 클래스 10~14개를 고정한다. 예: Agent(주체·조직·역할), Policy/Rule, Procedure, ProcedureStep, Condition(자격·조건·예외), Quantity(금액·비율·기간·횟수), Schedule(시각·기간·일정), Object(대상: 상품·제도·서비스·시설), Document/Form, Channel, Term(용어 정의). 공통 속성: partOf, appliesTo, hasCondition, hasStep, hasQuantity, hasSchedule, requires, approvedBy, availableOn, description, value/unit.
- `tbox.py` `induce_tbox(conn)`:
  1. 문서별 요약 샘플과 제목을 모아 LLM 1회로 도메인 TBox를 제안받는다. 모든 클래스는 상위 클래스의 하위여야 하고, `domain_hint`(예: "증권 매매 업무", "인사 규정")와 역량질문 10개도 함께 낸다.
  2. 검증: 이름 규칙, 순환 없음, domain/range가 존재하는지, 클래스 수 상한(60)을 확인한다.
  3. **사람 승인 단계**: 제안은 `out/v2/tbox_proposal.json`에 쓴다. `out/v2/tbox_approved.json`이 있으면 그것을 쓰고, 없으면 제안을 쓰되 `approval=AUTO`로 기록해 빌드 로그와 viz에 표시한다.
  4. 오프라인이거나 실패하면 상위 온톨로지만 쓴다.
- `TBox` 모델에 필드가 필요하면 `kms/models.py`에 **기본값 있는 선택 필드로만 추가**한다(예: `domain_hint: str = ""`).
- 테스트: 가짜 LLM으로 증권 코퍼스 제안과 인사 규정 코퍼스 제안을 각각 넣고 검증과 병합을 통과하는지 확인한다.

## 의존 순서
- E7 `upper.py` 클래스 목록 → E6·E1이 참조한다. **E7은 upper.py를 먼저 커밋하고 Manager에게 알린다.**
- E8 `fast=True` → Manager 라우터가 쓴다.
- E2·E3 → Manager 라우터가 쓴다. 서로 독립이다.
- 그때까지는 각자 인터페이스대로 스텁·가짜 객체로 테스트한다.

## 완료 기준 (각자)
- `pytest tests` 전체 통과(기존 56개 포함), v1 코드는 무수정.
- 본인 브랜치에 커밋하고 Manager에게 `hc send t50 "[Engineer_N] 완료 — 요약 / 커밋 해시"`로 알린다.
- 작업 위치는 반드시 본인 worktree(절대경로)다. 시작 전에 `git merge Manager`를 한다.
