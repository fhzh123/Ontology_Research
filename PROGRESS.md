# PROGRESS — Ontology/RDB KMS (Manager 기록, 재개용)

> 크레딧이 끊기면: 이 파일 → CONTRACT.md → 각 엔지니어 worktree의 `notes/ENGINEER_N.md` 순서로 읽고 재개.
> 엔지니어 상태: `hc ls --table` (Manager=t50, E1=t4y, E2=t4z, E3=t51, E4=t52, E5=t55)
> 경로: `/Users/selectstar/Github/.worktrees/Ontology_Engineering-{Manager,Engineer_N}` (2026-12-18 이름 변경, 옛 Ontology_Research-* 경로는 심볼릭 링크로 유지)

## 결정 사항
- DB = SQLite(FTS5 trigram). Postgres 없음. EXCLUDE/bitemporal → gatekeeper 코드 + valid_from/to.
- 보고서의 국가·수수료 스키마는 안 쓰고 패턴만: 거버넌스 헤더(claim)+타입별 시맨틱 뷰, PROV-O 스팬 출처, 6분류 라우팅, LCWA coverage, closure, 3-Tier 라우터, 골든 CQ 게이트.
- LLM: provider 스위치(openai/anthropic/offline) + 디스크 캐시(공용 `/Users/selectstar/Github/Ontology_Research/.cache/llm`). 키 없으면 offline(규칙 기반).
- 공용 venv: `/Users/selectstar/Github/Ontology_Research/.venv`
- 스캔 PDF: D09(22쪽 전부), D10(3쪽), D07(5쪽) 등 → 키 생기면 vision OCR.

## 분배 (2026-12-18)
| 엔지니어 | 터미널 | 에이전트 | 과제 파일 | 상태 |
|---|---|---|---|---|
| Engineer_1 | t4y | claude | TASKS/E1_extract.md (TBox, 추출, 정규화, TTL/SHACL, 품질) | ✅ 머지됨 |
| Engineer_2 | t4z | claude | TASKS/E4_store.md + E2_followup.md | ✅ 머지됨 |
| Engineer_3 | t51 | codex | TASKS/E3_ingest.md (PDF→청크, OCR) | ✅ 머지됨 (1243청크, OCR필요 35쪽) |
| Engineer_4 | t52 | codex | TASKS/E2_viz.md (HTML 시각화; 5h 한도 13%라 1:51PM 리셋 후 본격) | ✅ 머지됨 |
| Engineer_5 | t55 | grok | TASKS/E5_eval.md (골든 CQ, 평가) | ✅ 머지됨 |
| Manager | t50 | claude | kms/query 라우터, kms/cli.py, 통합/머지, docs/ 아키텍처 보고서 HTML | 진행 |

## 체크리스트
- [x] 계약(CONTRACT.md, schema.sql, models.py, llm.py, config.py) 커밋
- [x] 엔지니어 배정 전송 (E2↔E4 스왑: E4 codex 5h 한도 부족)
- [x] Manager: query router(kms/query/router.py) + cli(kms/cli.py) — offline 스모크 통과
- [x] 머지: 전원 머지 완료
- [x] offline end-to-end 빌드 (1243청크, 2924후보, claim NEW 2001/CORROB 208/CONFLICT 114, eval 6/58 — 규칙 기반 한계)
- [ ] API 키로 실제 빌드 + OCR
- [x] eval 실행 (offline 기준선)
- [x] viz 생성 (out/viz/index.html)
- [x] 아키텍처 보고서 HTML (docs/architecture.html, `python docs/build_report.py`로 재생성)

## 로그
- 계약 작성 및 커밋, 엔지니어 배정.
- E2(store, README, router 테스트), E3(ingest) 머지. 전체 테스트 통과. docs/build_report.py + report_template.html 작성.
- 전원 머지. offline 빌드/질의/평가 동작. quality.py row_factory 수정, router offline 랭킹 개선.
## 다음 할 일 (재개 시)
1. `.env`에 ANTHROPIC_API_KEY 또는 OPENAI_API_KEY → `python -m kms.cli build --reset` (OCR 35쪽 + LLM 추출; 캐시됨)
2. `python -m kms.cli eval` → 실패 유형 보고 router 프롬프트/추출 개선
3. `python docs/build_report.py` → 보고서 숫자 갱신
- CONFLICT 114건 표본 확인 → 대부분 거짓 충돌(표 행/열 맥락이 subject/scope에 안 들어감). E1에 TASKS/E1_fix_conflicts.md 배정 (진행중).
- 보고서: 빌드 모드(offline/LLM) 표시, hero 예시를 짧은 값으로. Chrome 확장 미연결로 스크린샷 검증 못함.
- 알려진 한계: offline에선 UNKNOWN 판별 불가(LLM judge 필요). LLM 호출 경로(_call)는 실제 API로 아직 미검증.
- E1 충돌 수정 머지: CONFLICT 114→17 (남은 것 상당수는 실제 문서 간 불일치: 해외주식 결제 T+1/T+2, 증거금률, 수수료율). 테스트 56 pass. 보고서 재생성.
- 상태: offline 기준선 완성. 다음은 API 키 넣고 스모크 → 전체 빌드 (위 '다음 할 일').
- 키 투입(.env, anthropic 우선). config: 빈 env값(KEY=)을 미설정으로 처리(버그 수정 — 모델명이 ''가 됐음).
- 속도/비용 개선: 추출·OCR 병렬(KMS_CONCURRENCY 기본 8), 헤딩 청크는 LLM 제외, Anthropic 프롬프트 캐싱(실측 cache_read 2,919토큰 확인).
- 시험 빌드(--limit-chunks 30, 문서 전체 고르게 샘플) 성공: OCR 35쪽 전부, TBox 26→60 클래스, 후보 120 → 저장 117, 기각 5. ask T3/T2 정상 답변.
- 다음: `python -m kms.cli build --reset` 전체(추출 ~470회 남음, 예상 ~10분/$3–6) → eval → docs/build_report.py
- 전체 LLM 빌드 완료(추출 7분, API 463회): claim 저장 NEW 1761/SPEC 264/CORROB 26/CONFLICT 37, 기각 176(스키마 112, 값불일치 60, 인용없음 4).
- CONFLICT 37 표본: 대부분 미국 서머타임/표준시(scope에 계절 없음) + KRX/NXT '정규장' 엔티티 병합 → 거짓 충돌. (다음 개선 후보)
- eval: 채점기 공백 정규화 버그 수정(골든 needle이 PDF 띄어쓰기 없는 원문). LLM 채점 36/58(62%), 규칙 19/58. unknown 5/5, citation 78%.
  실패 유형: T3 검색 누락("근거 없음" 오답, CQ17/29/40/41), 교육자료↔매뉴얼 충돌 질문 0/3, 부분 답변.
- 다음 개선 후보: (1) T3 검색 k↑ + 같은 쪽 인접 청크 확장 + 문서유형 다양성 (2) 추출 프롬프트에 서머타임/시장 구분을 scope로 (3) 충돌 질문은 v_conflict 근거 주입

## v2 (3초 응답) 기획 — 2026-12-18
- 실측: 비LLM < 0.2s, 지연 = LLM 순차 호출(최대 4회). Sonnet 5.5 thinking 기본 ON(TTFT 2.8s), OFF 시 1.8–2.1s 완료, Haiku 1.0s.
- 엔지니어 5명 제안서(각 worktree notes/V2_PROPOSAL_ENGINEER_N.md) → TASKS/V2_PLAN.md 초안 → 교차검토 반영(v0.2).
- 사용자 결정 대기: SLA 정의(검증된 최종 답변 vs 첫 글자), 모델 A/B, 자유 Text-to-SQL 동기경로 제외.

## 2026-12-18 v1/v2 분리 + v2 구축 착수 (Manager)
- v1 동결: 태그 `v1.0`, 코드 `kms/v1/`. 전체 빌드 산출물은 `out/v1_full/`로 보존(평가 36/58).
- `kms/v2/`는 v1 복사본에서 시작했다. `--ver v1|v2`, 산출물은 `out/<ver>/`.
- 회귀 확인: v1 30건 빌드에서 LLM 실호출 0회(캐시 97회 적중), 클래스 60, 후보 120, NEW 117, REJECT 5, SUPERSEDE 1로 이전과 같다. 테스트 56개 통과.
- 엔지니어 8명 배정은 `TASKS/V2_BUILD.md`에 있다. E6(Grok)·E7(Neon)·E8(Carbon) 합류, 워크트리는 `Ontology_Engineering-Engineer_6..8`.
- 다음 단계: 엔지니어 완료 보고 → 머지 → Manager가 v2 라우터 작성 → v1·v2 30건 빌드와 질문 지연 비교 → 사용자 보고.

## 2026-12-18 v1 vs v2 30건 시험 결과 (Manager)
- 엔지니어 8명 작업 머지를 마쳤다(E1~E8). 테스트 110개 통과, 분리 이후 kms/v1은 변경 없음, v1 30건 빌드는 실호출 0회로 재현된다.
- v2 빌드(30청크): TBox를 금융 시드 없이 자동 생성했다. domain_hint="증권사 주식 매매제도·해외주식 실무 및 전자인증 업무", 클래스 36개(상위 13 + 유도 23), approval=AUTO. 후보 211 → 저장 203, 기각 8. v1은 같은 청크에서 저장 118.
- E1 수정 내역: hasQuantity·hasSchedule에 리터럴이 붙은 후보를 둘로 나눴다. FAIL_SCHEMA 53건 → 0건.
- 질문 6개, 콜드 캐시(LLM 실제 호출): v1 중앙값 8.3초(최대 18초), 3초 이내 0/6. v2 중앙값 2.3초(최대 2.66초), 3초 이내 6/6. 내용 정답 5/5, 미수록 UNKNOWN 1/1.
- v2 지연 분석: 수집 6~27ms, LLM 1회 TTFT 약 1초 + 출력 생성(약 180 tok/s). 그래서 답변을 최대 3문장, max_tokens 450으로 제한했다. Haiku는 출력이 길어져서 이 문항에서는 오히려 느렸다(4.6초).
- 결과 파일: out/compare_30/results.json
- 다음 단계: v2 전체 빌드와 58문항 평가(E5 compare.py로 v1·v2·사내 시스템 비교). 사내 시스템은 HttpAnswerer 엔드포인트가 필요하다.

## 2026-12-18 v1 vs v2 전체 비교 완료 (Manager)
- v2 전체 빌드(out/v2_full): 클래스 36, 엔티티 2,039, 사실 3,411, 충돌 18, 실호출 468회. v1은 60 / 865 / 2,064 / 37.
- 58문항 콜드 평가(out/compare/qa_v1.json, qa_v2.json):
  - v1: LLM 채점 35/58, p50 11.1초, p95 28.4초, 3초 이내 7/58
  - v2: LLM 채점 37/58, p50 2.2초, p95 2.84초, 3초 이내 58/58
- 미수록 판정: v1 5/5, v2 4/5. 인용 정확도: v1 77%, v2 78%.
- 회귀: v1 동결 정답 36개 중 v2가 놓친 9개는 CQ07, 12, 15, 19, 20, 30, 44, 49, 55. 대신 v2가 새로 맞힌 문항이 있다.
- 정성(루브릭 1~5, A/B 순서 섞음): v2 29승, v1 23승, 무 1. v2는 인용·간결성·근거 없는 내용 억제가 우세하고, v1은 정확성·완결성이 조금 앞선다.
- 비교 HTML: out/compare/index.html = docs/v1_v2_comparison.html(7개 섹션, 오프라인 단일 파일). 재생성은 python -m viz.build_compare
- 다음 후보: v2 회귀 9문항 원인 분석, 사내 시스템 HttpAnswerer 연결.

## 2026-12-19 EVAL2: Study 2 평가 데이터셋·평가 파이프라인 (Manager)
- 코드는 `kms/eval_v2/`에 있다. 담당은 corpus·roles·nugget_spec(Manager), generate(E7), qc(E3), schema·cli(E8), judge·attribute(E2), systems·aggregate(E5), quality_v2(E9), report(E1)이다. 순수 RAG 베이스라인은 `kms/baselines/rag.py`(`--ver rag`)이고, v2와 같은 검색기·프롬프트·예산을 쓰며 사실만 뺐다.
- 데이터셋: 원문만 보고 생성한 후보 500개에서 QC를 거쳐 100문항을 남겼고 `data/eval2/frozen/`에 고정했다(sha256 5cd1b223…). A6 0개, 진짜 A7 0개, Tier 3 0개이고, G5 사람 검토 15문항은 대기 중이다.
- 오프라인 정확도: v1 0.63, v2 0.76, rag 0.76(ΔOnto 0.00). v2는 A5 0.73 대 0.55로 앞서고 A8 0.47 대 0.71로 뒤진다. 운영 2.7초 체제에서 폴백은 v2 44%, rag 35%다.
- 상세 내용은 `docs/eval2/RESULTS.md`, HTML은 `docs/eval2/{dataset_pipeline,eval_pipeline,results}.html`에 있다.
- 다음 할 일: A6·A7·Tier 3를 보강하고, G5 사람 검토와 PPI 보정을 한다. v2에 A8 기권 경로를 만들고(§4.3 후속), 사내 시스템 HttpSystem 연결과 인사 규정 코퍼스 실행을 한다.
