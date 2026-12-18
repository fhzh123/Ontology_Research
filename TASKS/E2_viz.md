# Engineer_2 — Visualization HTML (viz/)
먼저 TASKS/COMMON.md 수행. **`/frontend-design:frontend-design` 스킬을 먼저 호출**하고 그 지침대로 디자인 방향을 정한 뒤 만든다. 사용자는 "온톨로지화가 잘 됐는지 눈으로 확인"하는 게 핵심 목적이다. 예쁘고, 밀도 있고, 탐색 가능하게.
## 해야 할 일
- `viz/build_viz.py: build_viz(db_path, out_dir, quality: dict|None=None, eval: dict|None=None) -> list[Path]` — SQLite(kms/schema.sql 스키마)를 읽어 JSON을 **HTML에 인라인 임베드**한 정적 페이지 생성(서버 불필요, file://로 열림). 외부 JS는 CDN 1~2개까지 허용(예: cytoscape 또는 d3), 오프라인 대비 실패 시 표는 보이게.
- 단일 `out/viz/index.html` (탭/사이드 내비) 권장, 섹션:
  1. **Overview**: 문서 10종 카드(쪽수/청크/OCR/클레임 수), 파이프라인 단계별 수치(청크→후보→검증통과→라우팅 분포→충돌), 품질 게이트(quality_report) 신호등.
  2. **Ontology (TBox)**: 클래스 계층 트리 + 속성(domain→range) 그래프. 클래스 클릭 → 정의, rigidity, 인스턴스 목록.
  3. **Knowledge Graph (ABox)**: 엔티티-관계 네트워크(클래스별 색), 검색, 노드 클릭 → 사실 목록 + 각 사실의 원문 인용/문서/쪽.
  4. **RDB Explorer**: 테이블/뷰 목록, ERD(테이블 관계), 각 테이블 행 미리보기(페이지네이션/필터).
  5. **Provenance**: 문서 → 청크 → 클레임 드릴다운, 인용 부분 하이라이트, CORROBORATION(여러 출처)/CONFLICT 강조.
  6. **Conflicts & Quality**: conflict_queue, rejected_claim 사유 분포, unresolved_alias.
  7. **QA**: qa_log(질문, tier, SQL, 답, 인용) 및 eval 결과(있으면).
- 데이터가 비어있어도 깨지지 않게(빈 상태 디자인). 개발용으로 `tests/viz/fixture_db.py`에 합성 DB 생성기를 만들어 그걸로 렌더 확인. 브라우저 스크린샷 확인 가능하면 해서 다듬기.
- 한국어 UI, 다크/라이트 중 하나 확실하게. 노드 수백~수천 개에서도 쓸 만하게(클래스 필터, 이웃 n-hop 보기).
