# Engineer_4 — Storage & Gatekeeper & Semantic Views (kms/store/)
먼저 TASKS/COMMON.md 수행. 보고서 §2.4(6분류 게이트, PROV-O), §2.3(LCWA), §2.5(시맨틱 계약) 읽기.
## 해야 할 일
- `db.py`: `connect(path, reset=False)` (schema.sql 적용, WAL, foreign_keys), `save_tbox(conn, tbox)` (onto_class/onto_property upsert).
- `gatekeeper.py: ingest_claim(conn, cand) -> GateDecision`
  1. 스키마 검사: prop_id 존재, object/datatype 일치, 엔티티 class가 domain 하위(onto_class 계층) — 위반 FAIL_SCHEMA.
  2. 스팬 왕복 검증: quote가 chunk.text에 (공백 정규화 후) 존재 → 아니면 FAIL_QUOTE_NOT_FOUND; value_num/value_text 속 숫자가 quote에 없으면 FAIL_VALUE_NOT_IN_QUOTE. 통과 시 문서 기준 span_start/end 계산(chunk.char_start + 위치).
  3. 엔티티 upsert(entity_id 없으면 `{class_id}:{slug}` 생성, alias 등록).
  4. 6분류 라우팅(CONTRACT 핵심규칙 2). claim_id = 'C'+sha1(subject|prop|object or 정규화값|scope)[:10]. CORROBORATION은 claim_provenance 행 추가 + independent_sources++ (같은 doc 재등장은 카운트 X). CONFLICT는 conflict_queue + claim.status 처리 규칙 문서화.
  5. 모든 것을 한 트랜잭션(SAVEPOINT)으로.
- `ingest_coverage(conn, cov)`: coverage_statement 저장(approved_by NULL).
- `closure.py: rebuild_closure(conn)`: partOf(transitive) 객체 claim으로 entity_closure 재계산(깊이 포함, 사이클 감지 시 예외).
- `views.py: build_semantic_views(conn)` — Text-to-SQL에 노출할 "시맨틱 계약 표면":
  - `v_fact` (subject_label, subject_class, property(label_ko), object_label | value_text, value_num, unit, scope, condition_text, status, sources, doc_ids, pages)
  - 클래스별 피벗 뷰 `v_<snake_class>` (datatype 속성 → 컬럼, 다중값은 ' | ' 결합) — onto_property 기반 동적 생성
  - `v_conflict`, `v_provenance`(claim→문서/쪽/인용)
- `tier1.py`: find_entities(별칭/라벨/FTS 매칭, 점수순), facts(entity_id, prop_id) (closure로 상위 엔티티 상속 포함 표시 inherited_from), describe_schema(conn)(뷰 이름·컬럼·예시값 3개 — LLM 프롬프트용 텍스트).
- `tests/store/`: 6분류 각각 최소 1케이스, 왕복검증 실패, closure, 뷰 생성. 합성 픽스처로(다른 엔지니어 코드 의존 X).
