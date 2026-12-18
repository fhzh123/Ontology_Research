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
