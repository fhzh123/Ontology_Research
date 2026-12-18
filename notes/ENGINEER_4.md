# Engineer_4 · 정적 시각화

- Manager 계약 `d0c7ed1` 병합. 보고서 §2.3–2.5와 §3.1 확인.
- 전용 frontend-design 스킬은 미설치. 명세의 디자인 목표에 맞춰 밝은 한국어 화면을 구성했다.
- `viz.build_viz.build_viz(db_path, out_dir, quality=None, eval=None)`로 단일 `index.html` 생성. SQLite 읽기 전용 스냅샷과 CSS·JS를 인라인 임베드한다. Manager CLI의 `cmd_viz` 호출과 같은 시그니처를 사용한다.
- 개요, 클래스 계층 및 속성, 지식 그래프, RDB·외래 키, 원문 추적, 충돌·품질, QA·역량 평가 구현. 개요는 Manager CLI의 `3.extract`와 `5.gatekeeper` 완료 기록을 읽는다.
- 그래프는 클래스 필터, 별칭 검색, 1~3단계 이웃을 제공한다. 한 화면에 노드 60개와 관계 150개까지 렌더링한다. 원문 추적 등에서 쓰는 계약 테이블은 전체를 보존하며 기타 테이블·뷰의 RDB 미리보기는 1,000행까지 임베드한다. 화면에 전체 행 수와 미리보기 범위를 표시한다.
- 공용 venv에서 `KMS_LLM_PROVIDER=offline python -m pytest -q tests/viz` 5개 통과. Chrome `file://` 오프라인 세션에서 7개 화면, 교차 링크, 인용 강조, 필터·페이지네이션, 빈 스냅샷 및 엔티티 1,203개 스냅샷 검증. 데스크톱·모바일 스크린샷 확인. 검증 DB는 합성 픽스처다.
- 합성 DB 생성 명령은 `python tests/viz/fixture_db.py /tmp/ontology-fixture.db`이고, 대규모 그래프는 `--extra-entities 1200`으로 재현할 수 있다.
