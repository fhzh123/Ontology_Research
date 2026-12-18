# Engineer_2 후속 과제
먼저 `git merge Manager` (store 머지됨, kms/query/router.py·kms/cli.py·docs/ 추가됨).
1. `.env.example` (KMS_LLM_PROVIDER, ANTHROPIC_API_KEY, OPENAI_API_KEY, KMS_LLM_MODEL, KMS_VISION_MODEL, KMS_PDF_DIR, KMS_OUT_DIR) — 값은 비워둔다.
2. `README.md` 재작성: 목적, 설치(venv, requirements.txt), 실행(`python -m kms.cli build|ask|eval|viz`), 산출물 위치, 디렉터리 구조, offline 모드 설명. 간결하게.
3. `tests/test_query_router.py`: 합성 DB(store API로 TBox/claim 몇 개 적재 + chunk/FTS)에서 `kms.query.router.answer`가 offline 모드로 T1(사실)·T3(검색)·UNKNOWN을 각각 내는지 테스트. 버그를 찾으면 router.py는 직접 고치지 말고 hc send t50으로 알려줘.
완료 시 hc send t50.
