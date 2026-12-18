# v1 vs v2 시각 비교 리포트 (2026-12-18, Manager)

목표: v1과 v2를 **온톨로지, RDB, QA 정량, QA 정성** 네 측면에서 나란히 비교하는 HTML 한 장을 만든다. 나중에 사내 시스템을 세 번째 열로 붙일 수 있어야 하므로, 모든 JSON은 `systems: {"v1": …, "v2": …}` 구조로 시스템을 키로 둔다.

## 입력 데이터 (읽기 전용)
| 시스템 | DB | 비고 |
|---|---|---|
| v1 | `out/v1_full/kms.db`, `out/v1_full/quality.json`, `out/v1_full/eval/eval_result.json` | 전체 빌드, 평가 36/58 |
| v2 | `out/v2_full/kms.db`, `out/v2_full/quality.json` | **Manager가 전체 빌드 진행 중.** 끝나면 알린다. 그 전에는 `out/v2/kms.db`(30청크)로 개발한다 |

DB는 반드시 `file:...?mode=ro` URI로 열거나 복사본으로 쓴다. `out/v1_full`과 `out/v2_full`에는 쓰지 않는다.

## 산출물 (모두 `out/compare/` 아래)
| 파일 | 담당 | 내용 |
|---|---|---|
| `ontology.json` | **E7** | 아래 [E7] |
| `rdb.json` | **E2** | 아래 [E2] |
| `qa_v1.json`, `qa_v2.json`, `qualitative.json` | **E5** | 아래 [E5] |
| `index.html` (+ `docs/v1_v2_comparison.html`로 복사) | **E4** | 아래 [E4] |

코드 위치(본인 소유, 새 파일):
- E7: `kms/compare/ontology.py`
- E2: `kms/compare/rdb.py`
- E5: `kms/compare/qa.py`
- E4: `viz/build_compare.py`
- Manager: `kms/compare/__init__.py`와 CLI `python -m kms.cli compare`

각 모듈은 `build(out_dir: Path) -> Path`를 제공한다(생성한 JSON 경로를 반환). 테스트는 `tests/compare/`에 두고, 작은 합성 DB나 30청크 DB로 검증한다.

### [E7] 온톨로지 비교 `ontology.json`
- 각 시스템의 클래스 트리(부모-자식, 클래스별 엔티티·클레임 수, origin seed/upper/induced)와 속성 목록(domain·range·사용 횟수).
- 구조 지표: 클래스 수, 최대 깊이, 평균 분기수, 인스턴스 없는 클래스 비율, 미사용 속성 비율, OntoClean 위반 수.
- **v1↔v2 클래스 대응표**: 같은 원문 구간(chunk_id와 겹치는 quote)에서 나온 클레임 쌍을 기준으로, v1 클래스 X의 엔티티가 v2에서 주로 어느 클래스로 갔는지 상위 3개와 비율.
- **내용 커버리지**: v1 클레임의 원문 구간 중 v2 클레임도 덮는 비율과 그 반대. 문서별로도 낸다.
- 정성 분석: LLM 1회(캐시 사용)로 두 TBox를 비교한 한국어 소견 5~8개. 항목마다 "장점, 약점, 근거 예시" 형식이고, 결과는 `analysis` 필드에 넣는다.

### [E2] RDB 비교 `rdb.json`
- 테이블별 행 수, 클레임 상태(ACTIVE/CONFLICT/SUPERSEDED), 라우팅 6분류 분포(pipeline_run이나 claim 경로에서 가능한 만큼), 기각 사유 분포, 출처 검증률.
- 문서별 클레임 수, 엔티티당 클레임 분포(0건 엔티티 비율), 중복 의심 엔티티(정규화 라벨이 같고 클래스가 다른 경우) 수와 예시 10개.
- 충돌 목록 요약: 건수와 예시 10개(양쪽 값, 인용).
- 시맨틱 뷰 목록과 뷰별 행 수.

### [E5] QA 정량·정성
- `qa.py`는 `kms.eval.run_eval`/`compare.py`를 재사용해 골든 58문항을 시스템별로 돌린다. 문항별 답, 상태, 인용, 시간(ms)을 기록하고 LLM 채점(Sonnet 고정, 캐시)을 붙인다. 결과는 `qa_<sys>.json`이다.
  - **지연 측정은 콜드여야 한다**: 답변 LLM 캐시를 비운 별도 디렉터리(`KMS_CACHE_DIR`)를 쓴다. 채점 호출은 기존 공유 캐시를 써도 된다. 구현이 끝나면 30청크 DB로 3문항만 시험하고 Manager에게 알린다. **58문항 본 실행은 Manager가 v2_full 완료 후 지시한다.**
- `qualitative.json`: 문항마다 두 답을 루브릭으로 채점한다(각 1~5점). 루브릭은 정확성, 완결성(조건·단서 보존), 인용 충실도, 간결성, 근거 없는 내용 여부다. 위치 편향을 막기 위해 A/B 순서를 무작위로 섞고 승자를 기록한다. 시스템별 평균, 승/무/패, 대표 사례 6개(v2 우세 3, v1 우세 3)와 그 이유를 담는다.
- 문항 유형(질문 카테고리가 골든에 있으면 그것)별 정확도를 집계한다.

### [E4] HTML `viz/build_compare.py`
- 위 JSON 네 종을 읽어 정적 HTML 한 장(CDN 없이 인라인)을 만든다. 시스템 열은 JSON 키에서 동적으로 생성해서, 사내 시스템 열이 늘어도 코드를 고칠 필요가 없게 한다.
- 섹션:
  1. 한눈 요약(정확도, p50/p95, 3초 이내 비율, 클래스·클레임 수)
  2. 온톨로지 나란히 보기(클래스 트리 2열 + 대응 Sankey 또는 대응표)
  3. 구조·커버리지 지표
  4. RDB 지표
  5. QA 정량(지연 분포 그래프, 유형별 정확도)
  6. 정성평가(루브릭 레이더/막대 + 대표 사례 카드에 두 답을 나란히, 인용 포함)
  7. 문항 전체 표(필터·검색 가능)
- 스타일은 기존 `out/v1_full/viz/index.html`과 `docs/architecture.html`의 톤을 따른다(Pretendard, 빨강 #D7263D / 파랑 #1F5FBF / 앰버 #C98A00 / 바탕 #EEF1F5). v1·v2 색은 고정해서 쓴다.
- 데이터가 아직 없는 섹션은 "데이터 대기" 빈 상태로 렌더링한다. 개발 중에는 다른 담당자 JSON의 스키마 샘플(본인이 만든 가짜 데이터)로 작업하고, 실제 JSON이 오면 교체한다.
- Chrome에서 열어 확인한다(가능하면 스크린샷).

## 의존 순서와 규칙
- E7·E2·E5는 서로 독립이다. **각자 먼저 JSON 스키마 샘플(필드만, 값은 가짜)을 `out/compare/schema/<name>.sample.json`과 본인 브랜치에 커밋하고 E4(t52)와 Manager(t50)에게 알린다.** E4는 그 샘플로 화면을 만든다.
- 시작 전에 `git merge Manager`를 한다. kms/v1, 공용 코어, out/v1_full, out/v2_full은 수정 금지다.
- 완료되면 `hc send t50 "[Engineer_N] 완료 — 요약 / 커밋"`으로 알린다.
