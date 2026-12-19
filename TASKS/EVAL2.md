# EVAL2: Study 2 평가 데이터셋 + 평가 파이프라인 구현 (2026-12-19, Manager)

근거 문서: `research_docs/02_ontology_evaluation_dataset_pipeline/Ontology_Evaluation_Dataset_Pipeline_Report.md`(이하 "보고서"). 담당 절은 반드시 원문을 읽는다. 특히 §2, Finding 4·5·6, §4.

## 목표
1. **데이터셋 생성 파이프라인**: 원문만 보고 A1–A8 문항을 합성한 뒤(OntoBench-Gen) G1–G5 게이트로 거른다(OntoBench-QC). 결과는 `eval_dataset_v2.jsonl`이다.
2. **평가 파이프라인**: 세 시스템 **v1, v2, rag**(온톨로지 없는 청크 RAG)를 Offline·Online 두 체제로 돌리고, OntoJudge-v2(L1–L3)로 채점하고 F0–F6으로 실패 원인을 귀속한다. v1·v2에는 Tier-A 구조 게이트도 돌린다.
3. **결과 HTML 3종**: 데이터셋 파이프라인, 평가 파이프라인, 결과 비교.

기존 `kms/eval/`(58문항 개발 세트)은 **그대로 둔다.** `kms/v1`, `kms/v2`, 공용 코어는 수정 금지다(Manager가 추가한 trace 필드는 예외). 보고서 §4.3의 시스템 수정 제안은 이번 범위가 아니고, 결과 보고서에 후속 과제로 적는다. corpusfit(Tier-B), 2×5 전체 ablation, PPI 보정도 이번 범위 밖이다. 결과에는 "미보정"으로 표기한다.

## 고정 사항
- **코퍼스**: `out/eval2/raw_corpus.db`(이미 생성됨). v2_full에서 `document`와 `chunk`만 복사했다(1,297청크, sha256 `9894cd07…`). v1_full과 v2_full의 청크는 동일함을 해시로 확인했다.
  - 생성기와 QC는 **`kms.eval_v2.corpus.open_corpus()`로만** 연다. 이 함수는 authorizer로 온톨로지 테이블 읽기를 차단한다.
  - `kms.v1/v2/store/ontology/extract/query/versions`를 import하면 테스트(`tests/eval_v2/test_firewall.py`)가 실패한다.
- **모델 역할**(`kms/eval_v2/roles.py`의 `get_role_llm(role)`): generator=openai gpt-5.1, verifier_a=anthropic haiku-5.5, verifier_b=openai gpt-4.1-mini, judge=anthropic sonnet-5.5, reader=anthropic haiku-5.5. 디스크 캐시는 공유한다. 응답 시스템 셋은 모두 Sonnet이며 judge와 같은 계열이다. 이 점은 보고서에 공개한다.
- **산출물 경로** `out/eval2/`:
  - `raw_corpus.db`
  - `candidates.jsonl`(E7)
  - `qc_log.jsonl`, `eval_dataset_v2.jsonl`, `dataset_manifest.json`, `review_queue.jsonl`(E3)
  - `runs/<system>_<regime>.jsonl`(E5)
  - `judged/<system>_<regime>.jsonl`, `attribution.jsonl`(E2)
  - `gate_tierA.json`(E9)
  - `results.json`(E5 집계)
  - HTML은 `docs/eval2/{dataset_pipeline,eval_pipeline,results}.html`(E1)
- **청크 오프셋**: 스팬의 `start`/`end`는 해당 `chunk.text` 안의 문자 위치이고, `text == chunk.text[start:end]`가 항상 성립해야 한다.

## 데이터 계약

### 문항 레코드 (`candidates.jsonl`과 `eval_dataset_v2.jsonl`의 한 줄)
```json
{
  "qid": "Q0001",
  "archetype": "A1",                       // A1..A8 (보고서 Finding 4 표)
  "question": "…",
  "scope": {"subject": "…", "predicate": "…", "as_of": null, "conditions": ["…"]},
  "expected_state": "ANSWERABLE",          // ANSWERABLE | PARTIAL_CONSTRAINT_VIOLATION | CONFLICTING_SOURCES | LCWA_NEGATIVE | UNKNOWN_ABSTAIN
  "reference_answer": "…",                 // 사람이 읽는 모범 답(채점 기준 아님)
  "nuggets": [{"nid": "n1", "kind": "value|time|date|state|count|entity|step|text",
               "value": "0.015", "unit": "%", "comparator": "eq|ge|le|range|null",
               "polarity": "pos|neg", "vital": true, "span_ids": ["s1"]}],
  "spans": [{"sid": "s1", "chunk_id": "D02:p003:004", "doc_id": "D02", "page": 3,
             "start": 120, "end": 133, "text": "08:00 ~ 08:50", "sha1": "…"}],
  "proof_groups": [["s1", "s2"]],          // 답을 증명하는 스팬 조합(멀티홉은 2개 이상)
  "neg_certificate": [{"chunk_id": "…", "rank": 1, "score": 12.3, "label": "NEAR_MISS|LEAK|IRRELEVANT|null"}],  // A6·A8만
  "gen": {"model": "openai:gpt-5.1", "anchor_type": "…", "anchor_chunk": "…", "prompt_sha1": "…"},
  "tier": null, "sni": null,               // QC가 채움(1|2|3, 0..1)
  "qc": {"g1": null, "g2": null, "g3": null, "g4": null, "g5": "pending"}
}
```
조건부 규칙:
- A6은 폐쇄 근거 스팬이 필수다.
- A8은 nuggets와 spans가 비어 있어야 하고(`expected_state=UNKNOWN_ABSTAIN`), neg_certificate에 NEAR_MISS가 1개 이상 있어야 한다.
- A7은 서로 다른 값을 가진 스팬이 2개 이상 있어야 한다.

### 시스템 응답 (`runs/<system>_<regime>.jsonl`)
```json
{"qid": "Q0001", "system": "v1|v2|rag", "regime": "offline|online", "answer": "…",
 "status": "OK|UNKNOWN|CONFLICT|PARTIAL",
 "citations": [{"chunk_id": "…", "doc_id": "…", "page": 3, "quote": "…"}],
 "latency_ms": 2210.0, "timeout": false, "error": null,
 "trace": {"evidence_chunk_ids": ["…"], "evidence_claim_ids": ["…"], "raw": {}}}
```
- Offline: `KMS_V2_DEADLINE_S=60`.
- Online: 운영값 2.7초. `timeout`은 trace의 `llm_error=="timeout"`에서 가져온다. v1은 마감이 없으므로 두 체제가 같고, 한 번만 돌려 복사한다.
- 답변 LLM 캐시는 체제·시스템별 콜드 디렉터리를 쓴다(지연 측정용).

### 판정 (`judged/<system>_<regime>.jsonl`)
```json
{"qid": "…", "system": "…", "regime": "…", "pass": true, "decided_at": "L1|L2|L3",
 "state_pred": "ALLOWED|DISALLOWED|CONFLICT|UNKNOWN|ANSWERED", "state_ok": true,
 "vital_recall": 1.0, "nuggets": [{"nid": "n1", "verdict": "support|partial|miss|contradict"}],
 "unsupported_claims": 0, "citation_entails": true, "abstain_ok": null, "f1_flag": false, "notes": "…"}
```

### 귀속 (`attribution.jsonl`)
```json
{"qid": "…", "system": "…", "regime": "…", "cause": "PASS|F0|F2|F3|F4|F5|F6", "f1_flag": false, "why": "…"}
```

### Tier-A (`gate_tierA.json`)
`{"systems": {"v1": {"<metric>": {"value": 0.0, "threshold": "…", "pass": true, "definition": "…"}}, "v2": {...}}}`

## 담당 (터미널 id로 부름)

| 담당 | 파일(본인 소유, 새 파일) | 할 일 |
|---|---|---|
| **E7 t5c (Neon)** | `kms/eval_v2/generate.py`, `tests/eval_v2/test_generate.py` | **OntoBench-Gen**(보고서 Finding 4). ① 도메인 무관 앵커 규칙: 수량·시간 스팬, 열거·완전목록 표지("총 N개", "다음에 한함", "~만 가능"), 번호 절차, 포함관계("~에 속하는"), 예외·개정 표지("단,", "폐지", "변경", "시행"). 금융 단어를 하드코딩하지 않는다(다음 코퍼스는 인사 규정이다). ② 표면 언급을 정규화해 청크 간 다리 그래프를 만든다. ③ 문서 비례 쿼터로 A1–A8 후보를 만든다. 목표 T는 보고서 공식(이 코퍼스는 100)이고 후보는 5T. 20청크 이상 문서마다 최소 3문항, 한 문서는 20% 이하. ④ generator LLM이 앵커 스팬 주변 원문만 보고 질문과 정답 레코드를 쓴다. 오프셋은 코드로 계산해 검증한다. ⑤ A6·A8은 BM25(`rank_bm25`가 없으면 직접 구현) 상위 20개를 neg_certificate 후보로 저장한다(라벨은 QC). `generate(corpus_path, out_path, target=None, seed=0) -> dict(통계)` |
| **E3 t51 (codex)** | `kms/eval_v2/qc.py`, `tests/eval_v2/test_qc.py` | **OntoBench-QC**: 보고서 Finding 4의 G1–G5. G1: verifier_a와 verifier_b가 (질문, 근거 스팬)만 보고 독립적으로 너깃을 도출해 전단사로 일치해야 한다. G2: 스팬을 하나씩 지웠을 때 답이 바뀌는지, 질문과 근거의 LCS 비율이 0.25를 넘는지(넘으면 1회 다시 쓰고 재검사), BM25 top-1만으로 풀리는지. G3: neg_certificate에 두 검증자가 NEAR_MISS/LEAK/IRRELEVANT 라벨을 붙인다. G4: reader로 M0(BM25 top-5 청크), Oracle(정답 스팬), 스팬 제거 조건을 돌려 SNI와 Tier를 계산한다. G5: 검증자 불일치·경계 문항 15개를 `review_queue.jsonl`에 넣고 `g5="pending"`으로 둔다(사람 검토 대기, **사람 검증으로 표기 금지**). **중요: 청크 RAG가 풀 수 있다는 이유로 문항을 버리지 않는다.** Tier 1로 강등만 한다. 버리는 경우는 G1 실패, 오류, LEAK, 너무 쉬운 A8(근접 오답 없음)뿐이다. 최종 100문항을 아키타입·문서 쿼터에 맞춰 고르고, JSON Schema(E8) 검증을 거쳐 `eval_dataset_v2.jsonl`과 `dataset_manifest.json`(코퍼스 해시, 게이트별 생존 수, 모델, 시각, 데이터셋 sha256)을 쓴다. `run_qc(corpus_path, candidates_path, out_dir) -> dict` |
| **E2 t4z** | `kms/eval_v2/judge.py`, `kms/eval_v2/attribute.py`, `tests/eval_v2/test_judge.py` | **OntoJudge-v2**(Finding 6). L1: 결정적 정규화(비율·통화 유리수+단위, 시각 분 구간, 날짜 ISO, 상태 ALLOWED/DISALLOWED/CONFLICT/UNKNOWN)로 vital 너깃이 전부 결정적 타입이면 여기서 판정한다. L2: vital 너깃 엄격 재현율(support만 1)과 무근거 주장 수. 의역·극성만 judge LLM(NLI, JSON 스키마 검증 출력, 빈 사유는 미채점)으로 보낸다. L3: 인용 청크가 vital 너깃을 함의하는지 본다(페이지 일치 아님). UNKNOWN 문항은 상태가 UNKNOWN이고 값을 단정하지 않으면 통과한다. LCWA_NEGATIVE와 CONFLICTING_SOURCES 판정 규칙도 명시한다. **attribute.py**: F0(timeout) → F2(정답 스팬 청크가 evidence에 없고, v1·v2는 claim에도 없음) → F3/F4(v1·v2만: DB의 claim·provenance로 판단) → F5 → F6, F1 플래그. DB는 읽기 전용으로 연다. `judge_run(dataset_path, run_path, out_path)`, `attribute(dataset, judged_dir, runs_dir, dbs) -> path` |
| **E5 t55 (Grok)** | `kms/eval_v2/systems.py`, `kms/eval_v2/aggregate.py`, `tests/eval_v2/test_systems.py` | 시스템 어댑터(v1, v2, rag는 `kms.versions.load`, DB는 v1_full·v2_full 읽기 전용, rag는 v2_full의 chunk만 사용)와 Offline/Online 러너. 응답 레코드 형식으로 쓰고, 콜드 캐시와 지연·타임아웃 필드를 채운다. 문항별로 이어 받기를 지원한다(중단 후 재실행 시 이미 있는 qid는 건너뜀). `aggregate.py`는 judged와 attribution을 모아 `results.json`을 만든다: 시스템×체제별 정확도, 아키타입별·Tier별·문서별 정확도, Wilson 구간, 문서 군집 부트스트랩 구간, p50/p95/3초 이내, 폴백률, "3초 안에 폴백 없이 정답" 비율, ΔOnto=v2−rag, v1−rag, 문항별 전이(0→1, 1→0), 귀속 분포. **미보정 표기.** 사람이 사내 시스템을 붙일 수 있게 `HttpSystem(url, field_map)` 어댑터 자리도 만든다 |
| **E9 t5j (Grok, 신규)** | `kms/eval_v2/quality_v2.py`, `tests/eval_v2/test_quality_v2.py` | **Tier-A 구조 게이트**(보고서 Finding 1–3, §2 표, §5 성적표). LLM 호출은 0회다. 최소한 다음 지표를 낸다: CR_true(어휘 적합률), OntoClean 위반, LIR\*(정의 명시), AVR(abstract 직속 위반율), GTS, 루트 도메인 점유율, U(prop\|class), description 덤핑률, 별칭 해소율, 고아 비율, 교차 문서 엔티티 비율과 쌍 Jaccard, LCWA 배선(생성, 승인, 읽기 경로 유무), TSC_typed, 인용 길이 초과, 미모델링 조건 비율. 각 지표에 정의, 값, 초안 임계값, 통과 여부를 담는다. 보고서 §5의 v2 값과 대조해 차이가 나면 이유를 `notes/`에 적는다. `build(dbs: dict, out_path) -> Path` |
| **E8 t5d (Carbon)** | `kms/eval_v2/schema.py`, `kms/eval_v2/cli.py`, `kms/eval_v2/__main__.py`, `tests/eval_v2/test_schema.py`, README 절 | 위 "문항 레코드" JSON Schema(draft 2020-12, 조건부 규칙 포함)와 `validate(record) -> list[str]`. CLI는 `python -m kms.eval_v2 corpus|generate|qc|run|judge|attribute|tierA|aggregate|report|all` 단계별 실행이다. 각 단계는 위 담당자 함수를 호출만 한다(없으면 "미구현" 메시지). README에 실행법을 적는다. **schema.py를 가장 먼저 커밋하고 t5c·t51에 알린다** |
| **E1 t4y** | `kms/eval_v2/report.py`, `docs/eval2/*.html`(생성물), `tests/eval_v2/test_report.py` | **HTML 3종**. 작업 전에 반드시 `frontend-design`과 `impeccable` 스킬을 호출해서 따른다. 페이지마다 주제에 맞는 첫 화면을 둔다. 데이터셋 페이지는 생성된 문항 하나가 G1→G5를 통과하는 과정, 평가 페이지는 답 하나가 L1→L3을 거쳐 F 워터폴로 가는 과정, 결과 페이지는 시스템×Tier/아키타입 행렬과 ΔOnto다. 피할 것: 대문자 eyebrow, 가운뎃점 나열, 똑같은 카드 반복, 모노스페이스 라벨, 링크 뒤 화살표, 크림 배경+테라코타, 장식용 그라데이션. 기존 `docs/architecture.html` 톤(Pretendard, #D7263D/#1F5FBF/#C98A00, #EEF1F5)과 이어지게 한다. 오프라인 단일 파일이며 데이터는 out/eval2의 JSON에서 읽는다. 실제 데이터 전에는 계약 형식의 가짜 데이터로 만든다. 시스템 열은 데이터 키에서 동적으로 만든다(사내 시스템 대비) |
| **E4 t52 (codex)** | (코드 없음) | E1이 HTML을 내면 Chrome에서 데스크톱·모바일 스크린샷으로 검수하고 결함 목록을 E1과 t50에 보낸다. 그 전에는 대기한다 |
| **Manager t50** | `corpus.py`, `roles.py`, `kms/baselines/rag.py`, 통합, 실제 실행, PR | — |

## 순서
1. E8 `schema.py` → E7·E3에 알림.
2. E7 `generate` 시험(문서 2개, 후보 20개) → t50 보고 → Manager가 전체 생성 실행.
3. E3 `qc`도 E7의 시험 후보 20개로 시험 → 보고 → Manager가 전체 QC 실행 → 데이터셋 동결(해시).
4. 동결 후에만 E5 러너로 시스템 응답을 돌린다(Manager가 실행).
5. E2 judge·attribute, E9 Tier-A, E5 aggregate, E1 report.
6. 시험 실행은 각자 소규모(LLM 호출 수십 회 이내)로만 한다. **전체 실행은 Manager만 한다.**

## 공통 규칙
- 작업은 본인 worktree에서만 한다. 시작 전에 `git merge Manager`를 한다.
- 끝나면 `hc send t50 "[Engineer_N] 완료 — 요약 / 커밋"`으로 알린다.
- 막히면 짧게 t50에 묻는다.
