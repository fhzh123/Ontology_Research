# Ontology_Research — PDF → 온톨로지 + RDB 지식관리시스템(KMS)

증권사 교육자료/업무매뉴얼 PDF를 읽어 온톨로지(TBox/ABox)와 SQLite RDB를 만들고, 질문에 **출처(문서·쪽·원문 인용)** 와 함께 답한 뒤, HTML로 결과를 검증한다.
설계 계약: [CONTRACT.md](CONTRACT.md) · 구조 문서: `docs/architecture.html`

## 설치
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 값은 선택. 비워두면 offline 모드
```

## 실행
```bash
python -m kms.cli build [--reset] [--no-ocr] [--limit-chunks N]   # PDF 적재 → TBox → 클레임 추출/게이트 → 뷰 → TTL
python -m kms.cli ask "정규장 시작 시각은?"                          # 질의 (T1 사실 → T2 Text-to-SQL → T3 검색)
python -m kms.cli eval                                              # 골든 질문 평가
python -m kms.cli viz                                               # 정적 HTML 탐색기 생성
```

## 산출물 (`KMS_OUT_DIR`, 기본 `out/`, git 미추적)
| 경로 | 내용 |
|---|---|
| `out/kms.db` | SQLite KMS (문서·청크·TBox·클레임·출처·충돌 큐·시맨틱 뷰) |
| `out/ontology/*.ttl` | ontology / abox / shapes |
| `out/viz/*.html` | 온톨로지 그래프, RDB, 출처, QA 탐색기 |
| `out/eval/*.json` | 평가 결과 |

## 디렉터리
| 경로 | 역할 |
|---|---|
| `kms/ingest/` | PDF 파싱, OCR, 청크, FTS |
| `kms/extract/`, `kms/ontology/` | TBox 시드/유도, 클레임 추출, 별칭 정규화, TTL/SHACL, 품질지표 |
| `kms/store/` | DB, Gatekeeper(스팬 검증 + 6분류 라우팅), closure, 시맨틱 뷰, Tier-1 조회 |
| `kms/query/` | 질의 라우터 |
| `kms/eval/` | 평가 하네스 |
| `viz/` | HTML 탐색기 |
| `tests/` | pytest (`pytest tests`) |

## 핵심 원칙
- 출처 없는 사실 금지: 모든 클레임은 청크 원문의 정확한 부분문자열 인용과 문서 기준 span을 가진다.
- 같은 사실의 재등장은 CORROBORATION, 값이 다르면 CONFLICT/SUPERSEDE/SPECIFICITY_OVERRIDE로 분류한다.
- 문서가 "~만 가능"처럼 목록의 완전성을 말해도 사람이 승인하기 전에는 "없다"고 답하지 않고 UNKNOWN으로 둔다.

## Offline 모드
API 키가 없으면(`KMS_LLM_PROVIDER` 미설정) 자동으로 offline이다. 모든 단계가 규칙 기반 폴백으로 끝까지 실행되며, LLM 응답은 `KMS_CACHE_DIR`에 캐시된다.
offline 답변은 `PARTIAL` 상태로 온톨로지 사실 또는 관련 원문 발췌를 보여주고, 근거가 없으면 `UNKNOWN`이다.
`ANTHROPIC_API_KEY` 또는 `OPENAI_API_KEY`를 설정하면 같은 코드가 LLM 경로를 탄다.
