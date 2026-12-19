# Engineer_8 (Carbon) 작업 기록 (2026-12-18)

## 진행 및 완료 사항
- `kms/llm.py` (추가만, v1 무손상):
  - `complete_text` / `complete_json`에 `*, fast: bool = False, timeout: float | None = None` 키워드 인자 추가.
  - `fast=False`일 때: 캐시 키(`self._key(...)`)와 SDK HTTP 요청 바디/헤더/타임아웃이 기존 v1과 바이트 단위로 동일하게 유지됨.
  - `fast=True`일 때:
    - 캐시 키 마지막 파트에 `"fast"` 추가.
    - Anthropic 호출 시 `thinking={"type": "between_tools"}` 설정.
    - SDK 재시도 0 (`client.with_options(max_retries=0)`), `complete_json` JSON 재시도 0 (`eff_retries = 0`).
    - `timeout` 인자가 주어지면 SDK 옵션 및 요청 호출에 전달.
- `tests/test_llm.py`:
  - `fast=False`(기본값/명시적)일 때 기존 캐시 키 해시 일치 및 Anthropic/OpenAI 직렬화 HTTP 요청 바이트/헤더/타임아웃 완전 일치 증명.
  - `fast=True`일 때 `"fast"` 캐시 키 분리, `thinking={"type":"between_tools"}`, SDK 재시도 0(HTTP 500 1회 즉시 실패), JSON 재시도 0, `timeout` 전달 검증.
- `README.md`:
  - `--ver {v1,v2}` CLI 실행 예시, `out/<ver>/` 버전별 산출물 구조, `v1`(동결 기준선)과 `v2`(도메인 중립 TBox + `fast=True` 단일 LLM 3초 라우터) 차이 표 추가.

---

## EVAL2 작업 기록 (2026-12-19)
- `kms/eval_v2/schema.py` (`6218372` 선커밋 후 `t5c`, `t51` 알림 완료):
  - JSON Schema Draft 2020-12 (`ITEM_SCHEMA`) 및 결정론 검증기 `validate(record, strict_qc=None) -> list[str]`, `validate_jsonl(path)` 작성.
  - 조건부 아키타입 규칙: A6 폐쇄 근거 스팬 및 `neg_certificate` 필수, A7 서로 다른 값을 가진 스팬 2개 이상 필수, A8 `expected_state="UNKNOWN_ABSTAIN"` + 빈 `nuggets`/`spans`/`proof_groups` + `neg_certificate` 내 `NEAR_MISS` 필수(후보 생성 직후 G3 라벨링 전 `label=None` 허용, `strict_qc=True` 또는 라벨/Tier 부여 후 엄격 검사, `LEAK` 차단), 스팬 오프셋 길이 일치 및 `span_ids`/`proof_groups` 참조 무결성 검사.
- `kms/eval_v2/cli.py`, `kms/eval_v2/__main__.py`:
  - `python -m kms.eval_v2 corpus|generate|qc|run|judge|attribute|tierA|aggregate|report|all` 서브커맨드 구현.
  - 각 담당 모듈 함수를 동적 로드해 시그니처에 맞춰 위임 호출하며, 아직 없는 모듈은 `"미구현 (<module>.<fn>)"`을 출력하고 정상 종료.
- `tests/eval_v2/test_schema.py`, `README.md`:
  - Draft 2020-12 메타데이터, A1/A6/A7/A8 조건부 규칙, 오프셋/참조 오류, JSONL 중복 qid, CLI `corpus` 및 `미구현`/위임 호출 단위 테스트.
  - README에 `python -m kms.eval_v2` 실행법 및 역할별 모델 분리 안내 절 추가.
