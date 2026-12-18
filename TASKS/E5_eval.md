# Engineer_5 — Golden Competency Questions & Eval (kms/eval/)
먼저 TASKS/COMMON.md 수행. 보고서 §2.1(CQ), §5.3(Go/No-Go 게이트) 읽기.
## 해야 할 일
- PDF를 직접 읽고(`.venv/bin/python`에서 pymupdf로 텍스트 추출; 스캔본 D09/D10은 텍스트가 거의 없으니 제외하거나 이미지 확인 가능하면 포함) **골든 CQ 40~60문항**을 `kms/eval/golden_cqs.jsonl`로 작성:
  `{"id":"CQ01","question":"...","type":"lookup|time|numeric|procedure|negative|compare|conflict|unknown","expected_answer":"...","must_contain":["15:30","..."],"source":[{"doc_id":"D01","page":5,"quote":"원문 그대로"}],"difficulty":"easy|mid|hard"}`
  - 유형 분포: 단순조회, 시간(장 운영시간, 시간외), 수치(가격제한폭, 호가단위, 수수료/세금), 절차(인증서 발급 단계), 비교(KRX vs NXT), 부정(문서상 불가한 것), **미수록(UNKNOWN이어야 함)**, 교육자료↔업무매뉴얼 교차 확인.
  - quote는 PDF 텍스트에 실제로 있는 문자열이어야 함 → `tests/eval/test_golden.py`로 자동 검증.
- `kms/eval/run.py: run_eval(conn, answer_fn) -> dict` — 각 CQ에 대해 answer_fn 호출, 채점: must_contain 포함률, UNKNOWN 유형은 status=='UNKNOWN'이어야 정답, 인용 정확도(citation doc_id/page가 source와 일치), tier 분포. 결과를 `out/eval/eval_result.json`에 저장하고 요약 dict 반환. (LLM 채점 옵션은 키 있을 때만, 기본은 규칙 채점)
- 더미 answer_fn으로 하네스 테스트.
