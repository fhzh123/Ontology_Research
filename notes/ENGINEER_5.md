# Engineer_5 — Golden CQ & Eval

상태: 완료 (offline). 계약 파일은 수정하지 않음.

## 산출물
- `kms/eval/golden_cqs.jsonl` — 골든 CQ 58문항
- `kms/eval/run.py` — `run_eval(conn, answer_fn) -> dict`
- `tests/eval/test_golden.py` — 인용 실재 검증 + 더미/오라클 하네스
- 결과 파일: `out/eval/eval_result.json` (`KMS_OUT_DIR` 기준, gitignore)

## 문항 분포
lookup 8, time 8, numeric 12, procedure 6, negative 8, compare 8, conflict 3, unknown 5.
난이도 easy 15 / mid 30 / hard 13.

유형은 장 운영시간, 가격제한폭·호가단위, 수수료/세금, 인증서 발급 절차, KRX vs NXT, 문서상 불가, 교육자료↔업무매뉴얼 교차, 미수록(UNKNOWN)을 포함한다.

## 결정
- D09·D10은 스캔본이라 텍스트가 제목뿐(D09 약 600자, D10 약 100자)이다. 본문 인용이 불가능해 골든 출처에서 제외했다. OCR은 API 키가 없어 하지 않았다.
- quote는 pymupdf `get_text("text")`의 해당 페이지 정확 부분문자열만 사용한다. 표가 읽기 순서로 풀린 D05에서 열 귀속이 불명확한 수치는 국가명이 문장 안에 있는 것만 넣었다.
- UNKNOWN 5문항(신용융자 이자율, 비트코인 수수료, 코스피200 선물 승수, 연금저축 위탁수수료, ASX 정규장 시간)은 텍스트 층에 답이 없다. 스위스는 거래가능 10개국 열거에 없으므로 negative(포함되지 않음)이지 UNKNOWN이 아니다.
- 충돌 3건: (1) KRX 시간외단일가 16:00~18:00(D01) vs 26.09.14 폐지(D08), (2) NXT 애프터마켓 15:30 단일가 포함(D02) vs 15:40~20:00 요약(D08), (3) NXT 거래정지 종목의 익일 시간외단일가 가능(D02) vs 같은 폐지 기술(D08).
- 교차 일치: 가격제한폭 ±30%, 기준가=KRX 전일 정규장 종가, 프리마켓은 접속매매, 공매도는 메인마켓만, 3영업일째 수도결제, NXT Random End 없음.

## 채점
기본은 규칙 채점. `must_contain`은 답 문자열의 정확 부분문자열. unknown은 `status=='UNKNOWN'`이어야 하고, 출처가 없으면 인용을 달면 오답이다. 그 외는 바늘 전부 포함이고 status가 UNKNOWN이 아니어야 한다. 인용 정확도는 골든 source의 (doc_id, page)가 citation에 모두 있을 때의 비율. 통과는 내용과 인용을 모두 만족할 때. tier는 분포만 집계한다.
`use_llm=True`이고 키가 있을 때만 LLM 2차 의견을 붙인다. offline이면 `OfflineCacheMiss`/offline 분기로 규칙 점수를 유지한다.
`conn`에 `chunk` 테이블이 있으면 `db_grounding`으로 인용문이 같은 페이지 청크의 부분문자열인 비율을 덧붙인다. 채점 자체는 골든 파일을 기준으로 하며 DB가 비어 있어도 동작한다.

## 검증
`/Users/selectstar/Github/Ontology_Research/.venv/bin/python -m pytest tests/eval -q` → 8 passed.
오라클 answer_fn 통과율 1.0. 전부 UNKNOWN인 더미는 unknown만 통과.

## 남은 일
질의 라우터(Manager)가 `run_eval`에 연결되면 양성 CQ·UNKNOWN 게이트(목표 100%)를 이 세트로 측정하면 된다. D09/D10 OCR이 생기면 해외주식 업무매뉴얼 교차 문항을 추가할 수 있다. 계약 변경 요청 없음.

## v1·v2 비교 리포트 (QA)
- 스키마 샘플: `out/compare/schema/qa_v1.sample.json`, `qa_v2.sample.json`, `qualitative.sample.json`.
- `kms/compare/qa.py` `build(out_dir)`가 `qa_<system>.json`과 `qualitative.json`을 쓴다. 지연은 시스템별 빈 캐시 디렉터리에서 잰 콜드 시간이고, 채점 모델은 `claude-sonnet-5-5`(공유 캐시)이다. 정성 루브릭 5항목은 모두 5가 좋으며 A/B 순서는 문항마다 섞는다.
- 30청크 시험은 `build(out_dir, limit=3, dbs={"v1": ..., "v2": ...})`. 58문항 본 실행은 `build(Path("out/compare"))`이며 v2_full 이후에 한다.

## v2 평가 (추가만)
- `run_eval`은 문항별 `latency_ms`(answer_fn 벽시계), `within_3s`(3000ms, 예외는 실패), `llm_calls`(trace에 키가 있을 때만)와 요약 p50/p95·3초 이내 비율을 붙인다. 규칙 채점과 LLM 판정 시간은 시계 밖이다.
- `kms/eval/compare.py`의 `compare({"v1", "v2", "company"})`가 같은 문항으로 표를 만들고 `out/eval/compare.json`·`compare.html`에 쓴다. 사내 시스템은 `HttpAnswerer(url, request_fields, response_fields)`. 엔드포인트는 호출자가 나중에 넣는다. 클라이언트 timeout 기본 30초는 전송 한계이고 3초 SLA가 아니다.
- 회귀 게이트는 v1 LLM 정답 36개(`kms/eval/frozen_v1_ids.json`). `out/v1_full/eval/eval_result.json`이 있으면 그 파일의 `llm_correct == true`를 우선한다. 하나라도 빠지거나 `llm_correct`가 거짓이거나 판정 비트가 없으면 실패다. 규칙 통과 19/58은 게이트가 아니다.

## EVAL2 러너·집계
- `kms/eval_v2/systems.py`: `run_system(system, regime, dataset_path, out_dir, *, db_path=None, answer_fn=None, limit=None, resume=True)`. v1은 v1_full, v2·rag는 v2_full을 읽기 전용으로 연다. Offline은 `KMS_V2_DEADLINE_S=60`, Online은 2.7. v1은 한 번 답하고 다른 체제로 복사한다. 답변 캐시는 `out_dir/cache/<system>_<regime>` 콜드 디렉터리. 재실행은 이미 있는 qid를 건너뛴다. 사내 시스템은 `HttpSystem(url, field_map)`을 `answer_fn`으로 넘긴다.
- `kms/eval_v2/aggregate.py`: judged·runs·attribution을 모아 `results.json`. `calibration`은 `미보정`. ΔOnto는 체제별로 `v2_minus_rag`, `v1_minus_rag`. 전이 `left_vs_right`의 `0_to_1`은 right가 실패하고 left가 통과한 qid. 군집은 첫 스팬 `doc_id`, 없으면 첫 `neg_certificate` 청크의 문서 접두. `pass=None`은 미채점이라 정확도 분모에서 빼고 `n_ungraded`로 표시한다. 지연·폴백률은 미채점 문항도 포함한다.
- 전체 100문항 실행은 Manager만 한다. 이 워크트리에는 `out/v1_full`·`out/v2_full`이 없어 호출 시 Manager DB 경로를 넘긴다.
- 소규모 시험: 단위 테스트와 Manager 읽기 전용 DB에서 문항 1개 × v1/v2/rag Offline. 세 응답 모두 status OK, DB mtime 불변.
