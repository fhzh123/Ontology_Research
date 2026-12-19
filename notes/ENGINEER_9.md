# Engineer_9 작업 기록 (2026-12-19)

담당: Tier-A 구조 게이트. LLM 호출 0회. `kms/v1` · `kms/v2` · 공용 코어 · `kms/eval` 수정 없음.

## 산출물
- `kms/eval_v2/quality_v2.py` — `build(dbs, out_path) -> Path`, DB는 `?mode=ro`
- `tests/eval_v2/test_quality_v2.py` — 합성 DB 12건
- 측정 JSON(gitignore): `out/eval2/gate_tierA.json` (Manager `out/v1_full/kms.db`, `out/v2_full/kms.db` 읽기 전용)

## 고정한 정의
- **LIR\***: Round 2A 합의. 구조적 재화 테스트로 값 노드를 뺀 **주 엔티티**의 잎 인스턴스화율. Justified-General(MDL) 근사는 넣지 않음. 진단으로 R7(값 계열 클로저 제외) 0.687, R2(값 클래스만 제외) 0.789를 같이 기록.
- **AVR**: 스키마에 `abstract` 컬럼이 없어 정책 플래그(Concept/Object/Policy/Agent/Location/Document/Channel/Event)이면서 비리프인 클래스의 직속 엔티티 비율.
- **CR_true**: datatype 클레임 대비 선언 range 어휘 적합. boolean/date/duration 포함(exporter 버그와 분리).
- **GTS**: `description` 등 범용 텍스트 클레임 비율. 파싱 실패 `formula`가 있으면 분자에 가산.
- **OntoClean**: 강직성은 DB `rigidity`. I/U/D는 상위 클래스 표에서 상속. `CustomerType`은 −I 범주(Finding 3).
- **LCWA 읽기 경로**: 질의 경로 소스에 `coverage_statement` SELECT가 있는지 검사.

초안 임계값은 보고서 Finding 1 표·§5를 따름. 코퍼스 1개라 보정되지 않음.

## 보고서 §5 (v2_full) 대조

| 항목 | §5 | 측정 | 차이 |
|---|---|---|---|
| CR_true | 0.998 | 0.9978 (무효 5 / datatype 2310) | 반올림. 게이트 ≥0.99 통과 |
| LIR* | 0.640–0.789 | 0.6402 (R1). R7 0.6872, R2 0.7889 | 없음. 게이트는 R1 정의 |
| AVR | 7.0% (143) | 0.0701 (143/2039) | 없음 |
| GTS / 루트 / U | 0.278 / 0.566 / 0.452 | 0.2776 / 0.5658 / 0.4515 | 반올림 |
| 별칭 / 고아 | 0.809 / 0.023 | 0.8091 / 0.0231 (47/2039) | 반올림. 고아는 0.02 기준 실패(§5는 경계) |
| LCWA | 42 생성, 승인 0, 읽기 없음 | 동일, read_path=false | 없음 |
| TSC_typed | 0.211 | 0.2113 | 없음. 초안 경보선 0.30 미달 |
| 인용 초과 / 미모델링 | 242 / 15.1% | 242 (2배 초과 18) / 0.151 (515/3411) | 없음 |
| 교차 문서 | 5.5%, Jaccard 0.000–0.051 | 112/2039=0.0549, paired 0.000–0.0511 | 없음 |

차이 나는 항목은 반올림뿐이다. LIR* 구간은 정의 세 가지를 모두 재현했다.

## v2 게이트 판정 (초안)
통과: CR_true, acyclic.
실패: OntoClean 2건(CustomerType ⊂ Agent 동일성·단일성), LIR*, AVR, GTS, 루트 점유, U, description 덤핑, 별칭, 고아, 교차문서, LCWA, TSC 경보, 인용 초과, 미모델링 조건.

## 시험
`pytest tests/eval_v2/test_quality_v2.py` 12 passed. 전체 DB 측정은 SQL만 사용.
