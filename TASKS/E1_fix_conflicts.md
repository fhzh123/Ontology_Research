# Engineer_1 수정 과제: 거짓 CONFLICT 줄이기 (규칙 추출기)
`git merge Manager` 후 작업. 현재 offline 빌드에서 CONFLICT 114건 중 표본 대부분이 거짓 충돌이다.
확인: `cd <Manager worktree> && sqlite3 out/kms.db "select * from v_conflict limit 30"` (또는 본인 worktree에서 `KMS_LLM_PROVIDER=offline python -m kms.cli build --reset` 후)
관찰된 원인:
1. 표의 다른 행(홍콩 10:15~10:25 / 10:30~12:30 / 14:00~16:00 등 세션별 시간)이 같은 subject('홍콩 장마감 동시호가')+scope ''로 들어가서 충돌. → 행 라벨/열 헤더/세션명을 subject 또는 **scope**에 넣을 것(condition_text만으론 게이트 키가 안 바뀜).
2. 일본/상해 등 다른 시장 열의 값이 한 subject로 합쳐짐 → 열 헤더(시장명)를 subject에 반영.
3. '주문접수시간' vs '체결시간'처럼 scope는 맞는데 08:40/16:00 두 값 — 장전/장후 구분이 subject에서 빠짐.
4. 단서("신규상장당일") 붙은 값(KRX 가격제한폭 30% vs 60%)은 scope에 단서 요약을 넣을 것.
목표: 진짜 충돌(교육자료↔업무매뉴얼 값 불일치)만 남기고 CONFLICT를 크게 줄이기. 클레임 수가 크게 줄면 안 됨. kms/extract/ 만 수정, tests/extract 통과 유지.
끝나면 빌드 결과의 route 분포 + 남은 CONFLICT 표본 5건을 notes에 적고 hc send t50.
