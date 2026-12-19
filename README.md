# Ontology_Research — PDF → 온톨로지 + RDB 지식관리시스템(KMS)

증권사 교육자료/업무매뉴얼 PDF를 읽어 온톨로지(TBox/ABox)와 SQLite RDB를 만들고, 질문에 **출처(문서·쪽·원문 인용)** 와 함께 답한 뒤, HTML로 결과를 검증한다.
설계 계약: [CONTRACT.md](CONTRACT.md) · 구조 문서: `docs/architecture.html`

## 설치
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 값은 선택. 비워두면 offline 모드
```

## 실행 (`--ver v1|v2`, 기본 `v1`)
모든 CLI 서브커맨드는 `--ver {v1,v2}` 플래그를 받으며, `KMS_OUT_DIR`을 별도로 지정하지 않으면 버전별로 `out/v1/`, `out/v2/`에 산출물을 분리 저장한다.

```bash
# v1 (기본값, 동결 기준선)
python -m kms.cli build [--reset] [--no-ocr] [--limit-chunks N] [--ver v1]   # PDF 적재 → TBox → 클레임 추출/게이트 → 뷰 → TTL
python -m kms.cli ask "정규장 시작 시각은?" [--ver v1]                        # 질의 (T1 사실 → T2 Text-to-SQL → T3 검색)
python -m kms.cli eval [--ver v1]                                            # 골든 질문 평가
python -m kms.cli viz [--ver v1]                                             # 정적 HTML 탐색기 생성

# v2 (도메인 중립 TBox + 3초 목표 단일 LLM 호출 라우터)
python -m kms.cli build --reset --limit-chunks 30 --ver v2
python -m kms.cli ask "정규장 시작 시각은?" --ver v2
python -m kms.cli eval --ver v2
python -m kms.cli viz --ver v2
```

## 버전 비교 (`v1` vs `v2`)
| 구분 | `v1` (`kms/v1/`, 기본값 · 동결) | `v2` (`kms/v2/`) |
|---|---|---|
| TBox / 도메인 | 금융(증권) 시드 TBox + LLM 확장, 증권 별칭·문서 규칙 내장 | 도메인 중립 상위 온톨로지 + 코퍼스 기반 TBox 유도(인사·휴가 규정 등 범용, 별칭 팩 선택 분리) |
| 질의 라우터 | 3단계 순차 폴백(T1 사실 → T2 자유 Text-to-SQL → T3 검색), LLM 최대 4회 직렬 호출 | 결정론 일괄 근거 수집(속성 인지 사실·엔티티 서브카드·충돌·인접 확장 청크) + LLM 1회 호출(`fast=True`) + 인용 검증 |
| 응답 지연 / LLM 옵션 | 기본 호출(thinking 기본값, SDK/JSON 재시도 활성) | 3초 이내 목표: `fast=True`(thinking OFF, SDK·JSON 재시도 0회, `timeout` 마감시각), 검증 실패 시 재호출 없이 `PARTIAL` 강등 |
| 산출물 경로 | `out/v1/` (전체 빌드 보존본: `out/v1_full/`) | `out/v2/` (TBox 제안·승인 파일 `tbox_proposal.json` / `tbox_approved.json` 포함) |

## Study 2 평가 파이프라인 (`kms.eval_v2`)
온톨로지-블라인드 데이터셋 합성(OntoBench-Gen/QC, A1–A8 · G1–G5)부터 `v1`/`v2`/`rag` Offline·Online 실행, OntoJudge-v2(L1–L3) 채점, F0–F6 실패 귀속, Tier-A 구조 게이트, HTML 리포트 생성까지 단계별로 실행한다(산출물 기본 경로: `out/eval2/`, HTML: `docs/eval2/`).

```bash
python -m kms.eval_v2 corpus      # document+chunk만 복사한 방화벽 코퍼스(out/eval2/raw_corpus.db) 생성
python -m kms.eval_v2 generate    # OntoBench-Gen: A1~A8 후보 합성 (candidates.jsonl)
python -m kms.eval_v2 qc          # OntoBench-QC: G1~G5 + JSON Schema 검증 (eval_dataset_v2.jsonl)
python -m kms.eval_v2 run         # v1 / v2 / rag × offline(60s) / online(2.7s) 응답 수집 (runs/*.jsonl)
python -m kms.eval_v2 judge       # OntoJudge-v2(L1~L3) 문항별 판정 (judged/*.jsonl)
python -m kms.eval_v2 attribute   # F0~F6 실패 귀속 워터폴 (attribution.jsonl)
python -m kms.eval_v2 tierA       # LLM 0회 Tier-A 구조 품질 게이트 (gate_tierA.json)
python -m kms.eval_v2 aggregate   # 정확도·신뢰구간·지연·ΔOnto·전이 집계 (results.json, 미보정 표기)
python -m kms.eval_v2 report      # 정적 HTML 3종 생성 (docs/eval2/{dataset_pipeline,eval_pipeline,results}.html)
python -m kms.eval_v2 all         # 전체 단계 순차 실행
```
- 소규모 시험 옵션: `--target N`, `--limit N`, `--systems v2 rag`, `--regimes offline`, `--out-dir <경로>`.
- 역할별 모델 분리(`KMS_EVAL2_<ROLE>=provider:model`로 재정의 가능): `generator`(gpt-5.1), `verifier_a`(claude-haiku-5-5), `verifier_b`(gpt-4.1-mini), `judge`(claude-sonnet-5-5), `reader`(claude-haiku-5-5).

## 산출물 (`KMS_OUT_DIR`, 기본 `out/<ver>/`, git 미추적)
| 경로 | 내용 |
|---|---|
| `out/<ver>/kms.db` | SQLite KMS (문서·청크·TBox·클레임·출처·충돌 큐·시맨틱 뷰) |
| `out/<ver>/ontology/*.ttl` | ontology / abox / shapes |
| `out/<ver>/viz/*.html` | 온톨로지 그래프, RDB, 출처, QA 탐색기 |
| `out/<ver>/eval/*.json` | 평가 결과 |

## 디렉터리
| 경로 | 역할 |
|---|---|
| `kms/v1/` | 동결된 v1 파이프라인 (TBox, 추출, 규칙, 정규화, 3-Tier 라우터) |
| `kms/v2/` | v2 파이프라인 (상위 온톨로지·코퍼스 TBox, 범용 추출·규칙·카드, 일괄 근거 수집, 단일 호출 라우터) |
| `kms/versions.py` | `--ver v1\|v2` 버전 로더 |
| `kms/ingest/` | PDF 파싱, OCR, 청크, FTS (공용 코어) |
| `kms/extract/`, `kms/ontology/` | 추출 유틸, TTL/SHACL 내보내기, 품질지표 (공용 코어) |
| `kms/store/` | DB, Gatekeeper(스팬 검증 + 6분류 라우팅), closure, 시맨틱 뷰, Tier-1 조회 |
| `kms/eval/` | v1/v2 58문항 개발 평가 하네스 및 버전/사내 시스템 비교 (`compare.py`) |
| `kms/eval_v2/`, `kms/baselines/` | Study 2 온톨로지-블라인드 데이터셋·평가 파이프라인 및 순수 청크 RAG 베이스라인 |
| `viz/` | HTML 탐색기 |
| `tests/` | pytest (`pytest tests`) |
| `research_docs/` | 심층 연구 보고서 및 검증 원장 아카이브 (`01_*` KMS 아키텍처, `02_*` 온톨로지 평가·데이터셋 파이프라인) |

## 핵심 원칙
- 출처 없는 사실 금지: 모든 클레임은 청크 원문의 정확한 부분문자열 인용과 문서 기준 span을 가진다.
- 같은 사실의 재등장은 CORROBORATION, 값이 다르면 CONFLICT/SUPERSEDE/SPECIFICITY_OVERRIDE로 분류한다.
- 문서가 "~만 가능"처럼 목록의 완전성을 말해도 사람이 승인하기 전에는 "없다"고 답하지 않고 UNKNOWN으로 둔다.

## Offline 모드
API 키가 없으면(`KMS_LLM_PROVIDER` 미설정) 자동으로 offline이다. 모든 단계가 규칙 기반 폴백으로 끝까지 실행되며, LLM 응답은 `KMS_CACHE_DIR`에 캐시된다.
offline 답변은 `PARTIAL` 상태로 온톨로지 사실 또는 관련 원문 발췌를 보여주고, 근거가 없으면 `UNKNOWN`이다.
`ANTHROPIC_API_KEY` 또는 `OPENAI_API_KEY`를 설정하면 같은 코드가 LLM 경로를 탄다.
