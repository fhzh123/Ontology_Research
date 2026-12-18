# KMS 파이프라인 계약서 (v1) — 모든 엔지니어 필독

**목표**: PDF(증권사 교육자료/업무매뉴얼 10종) + API 키 → 온톨로지(TBox/ABox) + RDB(SQLite) KMS 구축 → 질문에 출처 인용과 함께 답변 → HTML로 온톨로지/RDB/출처/QA를 시각적으로 검증.
연구 근거: `/Users/selectstar/Documents/Ontology_RDB_KMS_Research_20261218/Ontology_RDB_KMS_Research_Report.md` (§2.3 LCWA, §2.4 6분류 게이트/PROV-O, §2.5 시맨틱 계약·Text-to-SQL, §3 3-평면 아키텍처). 보고서의 *국가·수수료 예시 스키마*는 쓰지 않고 **패턴만** 가져온다.

## 고정 사항
- **입력 PDF (git 미추적, 절대경로로만 접근)**: `/Users/selectstar/Github/Ontology_Research/*.pdf` — doc_id = 파일명 숫자 → `D01`..`D10`
- **공용 venv**: `/Users/selectstar/Github/Ontology_Research/.venv/bin/python` (pymupdf, rdflib, pyshacl, openai, anthropic, pydantic, pytest 설치됨). 새 패키지가 필요하면 Manager에게 요청.
- **DB**: SQLite 3.45 (FTS5 trigram). Postgres 미사용(설치 불가 환경). 보고서의 `EXCLUDE`/bitemporal 제약은 gatekeeper 코드 + `valid_from/valid_to` 컬럼으로 대체.
- **DDL**: `kms/schema.sql` · **데이터 계약**: `kms/models.py` · **LLM**: `kms/llm.py` · **설정**: `kms/config.py` — 이 4개는 Manager 소유. 수정 필요하면 `hc send t50`으로 요청.
- **환경변수**: `KMS_LLM_PROVIDER=openai|anthropic|offline` (키 있으면 자동), `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `KMS_LLM_MODEL`, `KMS_OUT_DIR`(기본 `<repo>/out`), `KMS_CACHE_DIR`(공용 캐시).
- **현재 API 키 없음 → offline 모드 필수**: 모든 단계는 키 없이 끝까지 돌아야 한다(규칙 기반 폴백, `OfflineCacheMiss` 처리). 키가 생기면 같은 코드가 LLM 경로를 탄다.
- **산출물**: `out/kms.db`, `out/ontology/*.ttl`, `out/viz/*.html`, `out/eval/*.json` (out/은 gitignore)

## 패키지 레이아웃과 소유권 (자기 디렉터리 밖은 수정 금지 → 머지 충돌 0)
| 경로 | 소유 | 내용 |
|---|---|---|
| `kms/ingest/` `tests/ingest/` | Engineer_3 | PDF→Document/Chunk, 스캔 페이지 감지·OCR, DB 적재, FTS |
| `kms/extract/` `kms/ontology/` `tests/extract/` | Engineer_1 | TBox 시드/유도, ABox 클레임 추출(LLM+규칙), 별칭 정규화, TTL/SHACL 내보내기, 온톨로지 품질지표 |
| `kms/store/` `tests/store/` | Engineer_2 | DB 열기/초기화, Gatekeeper(스팬 검증+6분류 라우팅), closure, 시맨틱 뷰, Tier-1 조회 함수 |
| `viz/` `tests/viz/` | Engineer_4 | DB를 읽어 만드는 정적 HTML 탐색기 (온톨로지 그래프/RDB/출처/QA) |
| `kms/eval/` `tests/eval/` | Engineer_5 | 골든 역량질문(CQ) 세트 + 평가 하네스 |
| `kms/query/` `kms/cli.py` `docs/` | Manager | 질의 라우터(T1→T2 Text-to-SQL→T3 검색), CLI, 통합, 보고서 |

## v1 / v2 분리 (2026-12-18)
- `kms/v1/` = 동결된 v1(태그 `v1.0`): tbox, extractor, rules, canonical, router. **수정 금지.**
- `kms/v2/` = v2. 파일별 담당은 `TASKS/V2_BUILD.md` 표를 따른다.
- 버전 선택은 `kms/versions.py` `load(ver)`, CLI는 `--ver v1|v2`, 산출물은 `out/<ver>/`. v1 전체 빌드 원본은 `out/v1_full/`.
- 공용 코어(ingest, store, llm, models, eval, viz, schema.sql)는 추가 변경만 허용한다. v1 캐시 키와 동작은 그대로 유지해야 한다.
- 위 표의 `kms/extract/`, `kms/ontology/`, `kms/query/` 중 tbox, extractor, rules, canonical, router는 `kms/v1/`로 옮겼다. `kms/extract/util.py`, `kms/ontology/export.py`, `kms/ontology/quality.py`는 공용으로 남는다.

## 모듈 간 인터페이스 (함수 시그니처 고정)
```python
# Engineer_3
kms.ingest.pipeline.ingest_all(pdf_dir: Path, conn: sqlite3.Connection, ocr: bool = True) -> dict   # stats
kms.ingest.pdf.parse_pdf(path: Path) -> tuple[Document, list[Chunk]]
# Engineer_1
kms.ontology.tbox.seed_tbox() -> TBox
kms.ontology.tbox.induce_tbox(conn) -> TBox            # seed + LLM 제안(offline이면 seed 그대로)
kms.extract.extractor.extract_chunk(chunk: Chunk, tbox: TBox) -> ExtractionResult
kms.extract.canonical.canonicalize(results: list[ExtractionResult], conn) -> list[ExtractionResult]  # entity_id 채움, unresolved 기록
kms.ontology.export.export_ttl(conn, out_dir: Path) -> list[Path]   # ontology.ttl, abox.ttl, shapes.ttl
kms.ontology.quality.quality_report(conn) -> dict      # OntoQA/OOPS!류 지표 + pySHACL 결과
# Engineer_2 (store)
kms.store.db.connect(path: Path, reset: bool = False) -> sqlite3.Connection   # schema.sql 적용
kms.store.db.save_tbox(conn, tbox: TBox) -> None
kms.store.gatekeeper.ingest_claim(conn, cand: ClaimCandidate) -> GateDecision
kms.store.gatekeeper.ingest_coverage(conn, cov: CoverageCandidate) -> None
kms.store.closure.rebuild_closure(conn) -> int
kms.store.views.build_semantic_views(conn) -> list[str]  # 생성한 뷰 이름
kms.store.tier1.find_entities(conn, text: str) -> list[dict]
kms.store.tier1.facts(conn, entity_id: str, prop_id: str | None = None) -> list[dict]  # 클레임+출처
kms.store.tier1.describe_schema(conn) -> str            # Text-to-SQL용 시맨틱 뷰 설명
# Engineer_5
kms.eval.run.run_eval(conn, answer_fn) -> dict          # answer_fn(question:str)->Answer
```

## 도메인 코어 TBox (시드; E1이 확장)
Market·Exchange(KRX/NXT/해외거래소) · TradingSession(정규장/시간외/프리·애프터마켓) · OrderType · OrderCondition · PriceLimit · TickSize · Fee/Tax · Settlement · SecurityProduct · Country · Currency · AuthMethod(간편인증/공동인증서) · Channel(HTS/MTS/영업점) · Procedure/ProcedureStep · Rule · Term.
관계 예: `partOf`(transitive), `tradedOn`, `hasSession`, `allowsOrderType`, `requiresAuth`, `hasStep`(+`stepOrder`), `appliesTo`; 값 속성: `startTime`, `endTime`, `rate`, `amount`, `limitPct`, `settlementDays`, `description`.

## 핵심 규칙 (보고서 패턴)
1. **출처 없는 사실 금지**: 모든 claim은 `evidence.quote`가 chunk.text의 정확한 부분문자열이어야 하고, 숫자 값은 quote 안에 등장해야 한다(스팬 왕복 검증). 실패 → `rejected_claim`.
2. **6분류 라우팅**: 같은 (subject, prop, scope)에 대해 같은 값·같은 문서=IDEMPOTENT_REPLAY, 같은 값·다른 문서=CORROBORATION(출처 추가), 더 구체적 scope=SPECIFICITY_OVERRIDE, 더 최신 valid_from=SUPERSEDE, functional 속성의 다른 값=CONFLICT(→conflict_queue), 그 외 NEW. 교육자료 vs 업무매뉴얼 중복(D01/D02↔D08, D03-05↔D09, D06/D07↔D10)이 실제 CORROBORATION/CONFLICT 데모 케이스.
3. **LCWA**: 문서가 "~만 가능", "다음과 같다(열거)"면 coverage_statement 후보. approved_by NULL이면 부정 답변 금지 → UNKNOWN.
4. **조건 보존**: "단, ~", "※ ~" 같은 단서는 condition_text + has_unmodeled_condition=1. 답변 시 원문 인용 동반.

## 협업 규칙
- 자기 브랜치(`Engineer_N`, 자기 worktree)에서 작업하고 **의미 있는 단위마다 commit**. push/merge는 Manager가 한다. 시작할 때 `git merge Manager`로 계약 파일을 받아온다.
- 자기 worktree에 `notes/ENGINEER_N.md`(진행/결정/남은 일)를 유지 → 크레딧 끊겨도 재개 가능.
- 완료/막힘 시: `hc send t50 "[Engineer_N] <한 줄 요약> — 자세한 건 notes/ENGINEER_N.md"`.
- 서브에이전트/다른 에이전트 실행 금지. 테스트는 `pytest tests/<자기영역>` 로 offline 통과 필수.
