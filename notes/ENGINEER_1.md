# Engineer_1 — Ontology & Extraction (DONE, offline)
## 구현
- `kms/ontology/tbox.py`: seed_tbox (26 클래스/26 속성, OntoClean rigidity, 루트 `DomainConcept` 추가), induce_tbox (offline→seed; LLM 제안은 merge_proposal이 명명/중복/OntoClean 검사 후 병합)
- `kms/extract/rules.py`+`extractor.py`: E3 청크(마크다운 표/문단) 규칙 추출. quote는 항상 chunk.text의 연속 슬라이스. LLM 경로는 비offline에서만, 실패/캐시미스 시 규칙 폴백.
- `kms/extract/canonical.py`: 별칭사전+표면형 정규화+유사도(≥0.92 병합, 0.75↑·포함관계는 unresolved_alias). entity/entity_alias를 INSERT OR IGNORE 로 upsert (FK 보장), part_of를 최종 id로 재매핑.
- `kms/ontology/export.py`: ontology.ttl / abox.ttl / shapes.ttl. functional은 `kms:FunctionalSlot`(주체·속성·scope별) + maxCount 1. datatype/range는 SHACL-SPARQL, domain은 Warning.
- `kms/ontology/quality.py`: OntoQA, OOPS!류, OntoClean, pySHACL, 출처율 dict.
## 결정/주의 (다른 엔지니어 확인 필요)
- 시각은 `HH:MM[:SS]` 0패딩으로 정규화(`8:00`→`08:00`; xsd:time 유효 + D01/D08 CORROBORATION 가능). 따라서 게이트의 "값이 quote에 있어야" 검사는 시각엔 숫자 비교(또는 value_num만)여야 함. value_num은 항상 quote에 리터럴로 존재(쉼표 포함 '45,450'은 value_num 45450 → 쉼표 제거 비교 필요).
- 표 헤더 없는 후속 청크는 모듈 상태 `_HEADER_MEMORY[doc_id]`로 직전 헤더 재사용 → 문서 순서대로 처리해야 함.
- D09/D10은 스캔(OCR 필요) → offline에서 0건. D06도 OCR 일부.
- circled 번호(①)는 stepOrder 미생성(quote에 숫자 없음).
## 검증
- 실제 PDF 전 청크(E3 parse): 클레임 약 2.9천 건(D01 349, D02 276, D03 851, D04 231, D05 893, D06 61, D07 179, D08 104), quote 부분문자열 위반 0.
- `pytest tests/extract` 11 passed (~10s; SHACL이 대부분).
## 남은 일
- LLM 경로는 키 없이 미검증. description 클레임 비중이 큼(노이즈) → 키가 생기면 LLM 우선.

## 후속: 거짓 CONFLICT 감소 (E1_fix_conflicts)
- 원인: 같은 문서 내 다른 표 행/열/페이지가 동일 (subject,prop,scope) 슬롯으로 들어감; canonicalizer가 '장전'/'장후' 같은 1글자 치환을 병합.
- 수정: `rules._disambiguate` — functional 속성(시각/요율/한도/결제일 등)은 같은 문서 안에서 다른 값이 오면 scope에 `#page.seq`를 붙여 슬롯 분리(교차 문서 불일치만 CONFLICT로 남김). canonical 유사도 병합은 삽입/삭제(부분문자열)만 허용.
- 빌드 결과(offline): NEW 2007, IDEMPOTENT_REPLAY 826, SPECIFICITY_OVERRIDE 219, CORROBORATION 192, CONFLICT 114→17. 후보 클레임 수 2924 유지.
- 남은 CONFLICT 표본: (1) 해외주식 오후장 종료 D05 16:00 vs D03 18:00, (2) 일본 오후장 시작 D05 13:55 vs D03 12:30(개정 전/후 시간표 혼재), (3) 미국 결제 T+2 vs 반대매매 문맥 T+1, (4) 해외주식 결제 T+1 vs T+3(시장 미특정 fallback '해외주식'), (5) 증거금 100% vs 스펙트럼증거금 50%(scope 미분리).

## v2 (E1 행): 도메인 중립 extractor/canonical, packs, 엔티티 카드
- `kms/v2/extractor.py`: 시스템 프롬프트에서 증권 제거, `tbox.domain_hint`(없으면 "업무 규정·매뉴얼")로 치환. scope/단서/예외/표 행-열 규칙을 일반화. (`TBox.domain_hint`는 E7이 모델에 추가하면 자동 사용 — getattr.)
- `kms/v2/canonical.py`: 별칭 사전 제거 → `kms/v2/packs/securities.py`(기본 미사용). 사용: `canonicalize(results, conn, pack="securities")` 또는 env `KMS_PACK=securities`. 범용 정규화는 NFKC(전각→반각)·장식기호·괄호 앞뒤 공백·공백·대소문자. 1글자 치환(정규직/계약직) 병합 금지 규칙 유지. `kms.extract.util` 의존 제거.
- `kms/v2/cards.py`(신규, E1 소유): `build_cards(conn, entity_ids=None)`, `get_cards(conn, entity_ids, prop_ids=None, max_chars)`, `cards_version(conn)`. `entity_card` 테이블은 cards.py가 IF NOT EXISTS로 생성(schema.sql 무수정). claim>12건이면 속성별 서브카드, 헤드카드에 별칭·건수·충돌 수. 각 줄에 claim_id, scope, 조건, 충돌표시, 출처(doc/page/인용 70자). SUPERSEDED 제외, claim 0건 엔티티는 카드 없음. 증분 갱신은 dirty 엔티티 id를 넘겨 재생성(gatekeeper 훅은 Manager/E2 연결 필요).
- 30건 샘플 오프라인 빌드 후 카드: 78행/34엔티티, 생성 0.01s, 조회 0.1ms.
- 미연결(Manager): 빌드 끝에 `build_cards(conn)` 호출, 질의 시 `get_cards`. 병합(Exchange/DomesticExchange)은 3단계 재빌드로 미룸.
- 테스트: tests/v2/test_extract.py 8개, 전체 `pytest tests` 64 passed. kms/v1·out/v1_full 무수정.

### v2: object 속성의 리터럴 분리 (FAIL_SCHEMA 대응)
- `canonical.split_object_literals`: hasQuantity/hasSchedule(range가 Quantity/Schedule 계열)에 value_num/value_text/unit이 붙은 후보를 (1) 리터럴 없는 object 클레임 + (2) object 엔티티 주어의 데이터 클레임(Quantity: value[+unit], Schedule: 시각 2개→startTime/endTime, 아니면 duration)으로 분리. evidence 동일 복사.
- object가 비어 있는 경우(Manager 빌드 FAIL_SCHEMA 53건 중 19건)는 object 엔티티를 `{subject} {값}` 라벨, 클래스=속성 range로 생성(entity 행도 삽입).
- 검증: Manager out/v2 rejected_claim FAIL_SCHEMA 53건 → 분리 후 gatekeeper `_check_schema` 52건 통과, 1건(hasCondition+리터럴)은 범위 밖.
- extractor 프롬프트 규칙 8 추가 → v2 LLM 캐시 키가 바뀜(재호출 필요).
