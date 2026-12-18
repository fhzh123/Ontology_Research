# 공통 시작 절차 (모든 엔지니어)
1. 당신의 worktree: `/Users/selectstar/Github/.worktrees/Ontology_Engineering-Engineer_N` (N=본인 번호, 1~8). 여기서만 작업. 시작 전 `git merge Manager`.
2. `git merge Manager` 로 계약 파일(CONTRACT.md, kms/schema.sql, kms/models.py, kms/llm.py, kms/config.py)을 받는다.
3. `CONTRACT.md` 전부 읽기. 연구보고서는 필요한 절만 읽는다(경로는 CONTRACT에).
4. Python: `/Users/selectstar/Github/Ontology_Research/.venv/bin/python` (pytest도 이 venv의 것).
5. `notes/ENGINEER_N.md`에 진행상황 갱신, 의미 단위마다 commit (메시지 끝에 `Co-Authored-By` 불필요).
6. 끝나면 `hc send t50 "[Engineer_N] DONE: ... "`, 막히면 `hc send t50 "[Engineer_N] BLOCKED: ..."`. 계약 변경이 필요하면 직접 고치지 말고 요청.
7. API 키가 아직 없다: offline 모드로 완결되게 만들고, LLM 경로는 kms/llm.py 사용(캐시 자동).
