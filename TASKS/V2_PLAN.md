# KMS v2 계획안 (초안 — 엔지니어 교차검토용)

목표: **질문 → 검증된 답변·인용 표시까지 3초 이내**, 정확도는 v1 기준선 이하로 떨어지지 않음.
근거: Manager 실측 + 5개 제안서 (`notes/V2_PROPOSAL_ENGINEER_{1..5}.md` 각 worktree).

## 합의된 진단 (5명 모두 일치)
- 비LLM 구간(엔티티 매칭·사실·검색·스키마) 합계 < 0.2s. **지연 = LLM 순차 호출 수 × 호출당 시간.**
- v1 라우터는 근거가 부족하다고 판단하면 다음 tier로 넘어가며 LLM을 최대 4회 직렬 호출 → 1.7~11s.
- Sonnet 5.5는 thinking이 기본 ON → 짧은 답에도 TTFT 2.8s. thinking OFF 1.8–2.1s 완료, Haiku 1.0s.
- v1 실패 1위는 검색 누락(거짓 UNKNOWN 6건), 충돌 질문 0/3.

## v2 핵심 설계: "한 번에 모으고, LLM은 한 번"
```
질문 ─▶ [결정론 수집 ≤0.2s, 병렬]                         ─▶ [LLM 1회, thinking OFF] ─▶ [검증 ≤0.15s] ─▶ 답변+인용
         ├ E2 facts_for_question: 속성 인지 상위 ~10 사실 (126행→10)
         ├ E1 엔티티 사실 카드 (빌드 시 선계산, scope·단서·근거 동봉)
         ├ E2 관련 클래스 뷰 행 (질문 엔티티 클래스만; 자유 SQL 생성 대신)
         ├ E3 청크 상위 8 + 같은 쪽 앞뒤 확장 (≤4,500자; 전체인용 확보 28→35/53)
         └ v_conflict 해당 행 (충돌 질문 대응)
```
- LLM 1회가 answer / status(OK·CONFLICT·PARTIAL·UNKNOWN) / used_evidence를 함께 낸다. 서버가 근거 ID를 원문 인용에 다시 연결·검증(E4).
- **LLM 자유 Text-to-SQL은 동기 경로에서 제외.** RDB는 계속 핵심이다: 사실·뷰 행·충돌을 SQL로 결정론 조회해 근거로 넣는다. 집계형(목록·개수·비교) 질문은 2단계에서 E2 SQL 템플릿으로 처리. ⚠ v1 정답 36개 중 13개가 T2 경로였으므로 E5 회귀 게이트로 반드시 검증.
- 2단계 옵션: 고신뢰 단일 사실 질문은 템플릿 직답(LLM 0회, E2-A) — eval로 안전성 확인 후.

## 예산 (E4 초안)
대기·HTTP·표시 0.30 / 수집 0.20 / 모델 완료 2.10 / 검증·기록 0.15 / 여유 0.25 = 3.0s.
모델 후보: Sonnet 5.5 thinking OFF vs Haiku 5.5 → **E5 하네스로 A/B** 후 결정(정확도 하한 통과하는 것 중 빠른 쪽).

## 회귀 게이트 (E5)
- v1 LLM 정답 36개 id 동결: 하나라도 오답이면 실패. unknown 5/5 유지. 거짓 UNKNOWN 6건 초과 금지. 인용 정확도 −2%p 이내.
- 충돌 3문항은 양쪽 값 또는 CONFLICT가 나와야 정답.
- 지연: 문항별 벽시계 p50/p95, 3초 이내 비율(타임아웃·오류 포함), llm_calls, 단계별 시각. 채점 LLM 시간은 제외.

## 단계와 담당
| 단계 | 내용 | 담당 |
|---|---|---|
| 0 | 라우터 trace에 단계별 시각·llm_calls 기록 / eval에 지연 열·회귀 게이트 | Manager / E5 |
| 1 | `facts_for_question`, 관련 뷰 행 수집, `describe_schema(question)` 가지치기 | E2 |
| 1 | 청크 같은 쪽 앞뒤 확장(+section_path 표기) | E3 |
| 1 | 엔티티 사실 카드 선계산(`entity_card`), 중복 엔티티(Exchange/DomesticExchange) 병합 | E1 |
| 1 | 라우터 v2: 병렬 수집 + LLM 1회 + 검증, thinking OFF, 마감시각 | Manager |
| 2 | 상주 질의 API(연결·SDK 재사용) + 질문 화면 + QA trace 펼쳐보기, 검증된 답변 캐시 | E4 |
| 2 | 집계형 SQL 템플릿, 템플릿 직답 | E2 |
| 3 | 서머타임·시장 scope 보강 재추출, 별칭 확충(intent 사전) — 정확도 개선, 재빌드 비용 발생 | E1 |

## 미결정 (사용자 확인 필요)
1. 3초 기준의 정의: **검증된 최종 답변 표시**(제안) vs 첫 글자 표시(스트리밍).
2. 모델: Sonnet thinking OFF vs Haiku — A/B 결과로 결정(제안).
3. LLM 자유 Text-to-SQL을 동기 경로에서 빼고 결정론 SQL 조회로 대체하는 것에 동의 여부.
