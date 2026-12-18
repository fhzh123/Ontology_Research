# Engineer_1 — Ontology & Extraction (kms/ontology/, kms/extract/)
먼저 TASKS/COMMON.md 수행. 보고서 §2.1(LLM4OL·OntoClean·OOPS!), §2.2(Docs-to-RDB, EDC 정규화), §3.1 ① 읽기.
## 해야 할 일
- `ontology/tbox.py`
  - `seed_tbox() -> TBox`: CONTRACT의 코어 클래스/속성을 한국어 라벨·정의·OntoClean rigidity와 함께 정의(예: Exchange rigid, 'Channel' 역할성은 anti-rigid 검토). 속성은 domain/range/functional/transitive 지정(예: startTime functional per scope).
  - `induce_tbox(conn) -> TBox`: 문서별 대표 청크 요약을 LLM에 주고 시드에 **추가할** 하위클래스/속성만 제안받음(OntoClean 기준 설명 포함) → 중복/명명규칙 검사 후 병합. offline이면 seed 그대로.
- `extract/extractor.py: extract_chunk(chunk, tbox) -> ExtractionResult`
  - LLM 경로: TBox(클래스·속성 목록)를 시스템 프롬프트에, chunk를 입력으로 `complete_json(..., ExtractionResult)`. 규칙: quote는 원문 그대로 복사, 수치는 quote 안에, 단서는 condition_text, 열거형 "~만 가능"은 CoverageCandidate, 포함관계는 part_of.
  - 규칙 기반 offline 폴백(OfflineCacheMiss 시): 표 행/"항목: 값"/"HH:MM~HH:MM" 시간대/"N%"/"N원" 패턴 → 시간·요율·가격제한 등 핵심 클레임. 품질보다 **end-to-end 동작**이 목적이지만 실제 PDF에서 수십 개 이상의 유효 클레임이 나와야 함.
  - 표(kind='table')는 행 단위로 처리, 헤더를 scope/subject 판별에 사용.
- `extract/canonical.py: canonicalize(results, conn)` — EDC식: 표면형 정규화(공백/괄호/영문약어: '한국거래소'='KRX'), 별칭 사전 + 같은 class 내 유사도(편집거리/포함) 병합, 애매하면 unresolved_alias에 기록(추측 연결 금지). entity_id=`{class_id}:{slug}`(slug는 한글 허용, 공백→_).
- `ontology/export.py: export_ttl(conn, out_dir)` — rdflib로 ontology.ttl(OWL 클래스/속성, rdfs:label@ko, subClassOf, 도메인/레인지), abox.ttl(엔티티·클레임; 클레임은 reification 또는 RDF-star 대신 `kms:Claim` 노드 + prov:wasDerivedFrom 문서/쪽), shapes.ttl(SHACL: functional 속성 maxCount, datatype, class).
- `ontology/quality.py: quality_report(conn)` — OntoQA(관계 풍부도, 상속 풍부도, 클래스별 인스턴스 분포), OOPS!류 자동검사(고아 클래스, 라벨/정의 누락, domain/range 누락, 사이클, 미사용 속성), pySHACL 검증 결과, 클레임 출처율. dict 반환(시각화가 이걸 표시함).
- `tests/extract/`: 실제 청크 몇 개(D05 표, D02 시간)로 규칙 추출 검증 + quote가 부분문자열인지.
