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
