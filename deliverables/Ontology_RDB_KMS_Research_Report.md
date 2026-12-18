# 온톨로지 기반 비정형 문서의 관계형 데이터베이스(Docs-to-RDB) 변환 및 Text-to-SQL 지식관리시스템(KMS) 구축 심층 연구 보고서

**Research Mode:** `ultradeep` (8-Phase Citation-Tracked Pipeline & 7-Agent Multi-Model Debate)  
**Date:** 2026-12-18  
**Research Organization:** Herdr Multi-Agent Research Lab (`Research_Manager`, `Researcher_1..5`, `Jr_Researcher`)  
**Verified Primary Sources:** 75 Peer-Reviewed Papers, W3C/ISO Standards, and Official Technical Specifications (`[1]`–`[75]`)

---

## Executive Summary

비정형 정책·규정 문서를 단순히 청크 단위로 분할해 벡터 색인하는 전통적 검색 증강 생성(Vector RAG)은 수치 비교, 자정을 가로지르는 시간 구간 연산, 허용 목록 부재에 따른 부정 판별, 그리고 상충하는 문서 유입 시의 지식 충돌 관리에서 구조적 한계를 드러낸다 [23, 24, 58]. 본 보고서는 비정형 문서를 도메인 온톨로지(Ontology)에 기반하여 정규화된 관계형 데이터베이스(RDB)로 컴파일하고, 원본 문서 스팬과 양방향 출처 계보로 결합한 뒤, 온톨로지 의미 계층이 투영된 Text-to-SQL 및 시맨틱 계약(Semantic Contract)을 통해 질의에 응답하는 **하이브리드 이중 저장소 지식관리시스템(Hybrid Dual-Store Ontology-RDB KMS)**의 이론적 토대, 최신 연구 트렌드, 평가 기준 및 실행 검증 아키텍처를 규명한다.

첫째, **"무엇이 좋은 온톨로지이자 좋은 RDB인가"**라는 근본 질문에 대해 단일 구조 점수가 아닌 **4계층 온톨로지 품질 게이트**와 **5대 RDB 논리 설계 기준**을 제시한다. 좋은 온톨로지는 OntoClean 메타속성(`+R/~R/+I/+U/+D`)으로 역할(`거래가능국가`)과 강직한 실체(`국가`), 부분-전체(`partOf`)와 분류 포섭(`subClassOf`)의 혼동을 차단하고 [1], OntoQA·OQuaRE·기호학 지표로 구조 균형을 감시하며 [3, 5, 33], OOPS!(41개 결함 중 33개 자동 탐지)로 모델링 결함을 제거한 뒤 [4, 28, 29], 역량 질문(Competency Questions, CQ) 통과율과 하위 Text-to-SQL 실행 정확도(EX)로 최종 검증된다 [2, 36, 37, 38, 39]. 좋은 RDB는 계층적 Key-Value 중첩의 접근 경로 편향을 제거한 Codd의 제3정규형(3NF) 기반 위에 공통 거버넌스 슈퍼타입과 강타입 도메인 서브타입(Class Table Inheritance), 이행 폐포 테이블(Closure Table), 그리고 타입화된 정책 수정자(Policy Modifier)를 결합한 구조다 [47, 48, 67, 68].

둘째, 7인 멀티에이전트 교차 토론과 PostgreSQL 16.2(47/47 통과)·PGlite(45/45 통과)·SQLite/pySHACL 실행 검증을 통해 세 가지 치명적 실무 함정을 발견하고 해결했다. ① 순수 OWL2(개방 세계 가정)가 `"스위스 거래 가능?"`에 *Unknown*만 내고, 반대로 단순 RDB `NOT EXISTS`(전역 폐쇄 세계 가정)가 미수집 `"일본"`과 `"한국"`까지 *거래 불가*로 오판하는 문제는 **목록 소유자 패턴 키 기반 국소 폐쇄 세계 가정(LCWA) 완전성 진술과 인간 승인 가드**로 해결했다 [8, 34, 69, 70, 71, 72]. ② `"프랑스 22시 수수료?"`에서 시간 위반이 행 전체를 지우는 **0-row 붕괴**와 `"스위스 5.4% 수수료 누출 vs 한국 3.2% 직접 수수료 증발"` 모순은 **투영-술어 분리(Projection-vs-Predicate Separation)**와 **운용 실효 뷰(`v_effective_country_trading_policy`) 및 가정 함수(`fn_whatif_fee`)의 물리적 격리**로 해결했다 [17, 43, 54]. ③ 적재 시점 지식 충돌은 SQL:2011 Bitemporal 반개구간 `[start, end)` 배타 제약(`EXCLUDE USING gist`), 다중 부모/다축 곱순서 파레토 지배 및 비순환 우위 관계(`>`), 다중 출처 지지(`CORROBORATION`) 분기, 그리고 원문 스팬 왕복 함의 검증으로 원천 차단된다 [9, 25, 59, 62, 74, 75]. 경제성 시뮬레이션 결과 본 아키텍처의 핵심 도입 가치는 질의당 토큰 절감이 아니라 **고위험 오답 및 규제 위반 비용 제거(손익분기 질의량 연 3,500~59,000건)**에 있다.

---

## 1. Introduction: 문제 정의, 연구 방법론 및 핵심 가정

### 1.1 동기 시나리오 및 숨겨진 공학적 난제 해부

기업 내 약관, 수수료표, 운영 지침과 같은 비정형 문서를 지식관리시스템(KMS)으로 구축할 때, 세 개의 단순해 보이는 문장만으로도 지식표현(Knowledge Representation), 데이터베이스 정규화, 그리고 자연어-SQL 변환(Text-to-SQL)의 핵심 난제가 동시에 출현한다. 본 연구의 기준 시나리오는 다음 세 문서로 구성된다.

- **문서 A (수수료 정책):** *"한국 주식거래 수수료는 3.2%이고, 유럽 내 주식거래 수수료는 5.4% 입니다."*
- **문서 B (거래시간 정책):** *"유럽 거래시간은 한국시간 기준 23:00-03:00 입니다."*
- **문서 C (거래가능 국가 정책):** *"거래 가능한 유럽 국가는 프랑스, 독일, 영국 입니다."*

이 코퍼스 위에서 사용자가 ① `"저 스위스 거래하고 싶은데요?"` 또는 ② `"프랑스 22시에 거래하려는데 수수료 얼마임?"`이라고 질의할 때, 피상적인 문서 구조화나 순진한 Text-to-SQL 파이프라인은 네 가지 지점에서 실패한다. 첫째, 문서 A는 `한국`(국가 단위)과 `유럽`(대륙/권역 단위)이라는 서로 다른 과립도(granularity)의 대상을 동일한 `주식거래 수수료` 속성에 매핑하며, 문서 A(`"유럽 내"`), 문서 B(`"유럽"`), 문서 C(`"유럽 국가"`)는 표면 문자열이 모두 다르다 [44, 45]. 둘째, `"스위스"`는 세 문서 어디에도 등장하지 않으므로, 외부 지리 계층 지식(`스위스 partOf 유럽`)과 문서 C의 열거 완전성(`프랑스, 독일, 영국`만이 허용된 전체 집합이라는 폐쇄 세계 규칙)을 결합해야만 `"거래 불가"`를 연역할 수 있다 [34, 71]. 셋째, `"프랑스 22시"` 질의는 `프랑스 → 유럽` 계층을 따라 수수료(`5.4%`)와 거래시간(`23:00-03:00 KST`)을 상속한 뒤 자정을 넘기는 구간(`23:00 > 03:00`)에 대해 `22:00`의 포함 여부를 판정하되, 거래시간이 아니라는 이유로 SQL `WHERE` 절이 결과 행을 제거해 버리면 수수료 `5.4%` 정보까지 소실되는 **공집합 붕괴(Empty-Set Collapse)**를 일으킨다 [17, 54]. 넷째, 추후 문서 D(*"영국 특별 우대 수수료 4.2%"*)나 문서 E(*"유럽 내 주식거래 수수료 4.9%"*, 개정 표시 없음)가 추가될 때, 시스템은 전자를 정상적인 **계층적 특수성 오버라이드(Specificity Override)**로 수용하고 후자를 **진짜 동기 지식 충돌(True Contradiction)**로 적재 시점에 격리해야 한다 [24, 58, 59, 62].

### 1.2 연구 범위 및 Herdr 7-에이전트 멀티모델 연구 방법론

본 연구는 `/claude-deep-research`의 8단계(`SCOPE → PLAN → RETRIEVE → TRIANGULATE → OUTLINE REFINEMENT → SYNTHESIZE → CRITIQUE → PACKAGE`) 파이프라인을 Herdr 멀티에이전트 환경 위에서 실행했다. 단일 모델의 확증 편향을 배제하기 위해 서로 다른 파운데이션 모델 계열로 구성된 7인 연구 조직을 편성했다. `Research_Manager`(`t4k`, Gemini 4 Carbon)가 전체 아키텍처 설계와 실시간 Herdr GPUI 소통 보드(`research-hq`)를 총괄하고, `Researcher_1`(`t4d`, Claude Opus 5.5)이 온톨로지 학습·평가·LCWA 이론을, `Researcher_2`(`t4f`, Gemini)가 Docs-to-RDB 추출·정규화·스키마 진화를, `Researcher_3`(`t4h`, OpenAI Codex)이 온톨로지 기반 Text-to-SQL·OBDA·시맨틱 계약을, `Researcher_4`(`t4m`, Gemini 4)가 지식 충돌 방지·Bitemporal PROV-O·RAG 패러다임 비교를, `Researcher_5`(`t4n`, Claude Sonnet)가 End-to-End PostgreSQL/SHACL 실행 검증 PoC 및 Devil's Advocate 비평을, `Jr_Researcher`(`t4j`, OpenAI Codex)가 전수 서지·수치 팩트체크 감사를 전담했다.

특히 1라운드 독립 심층 조사 이후, 트랙 간 설계 모순을 정면으로 충돌시키는 **2라운드 교차 토론(Cross-Agent Debate)**과 **실제 코드 교차 재현**을 수행했다. 이 과정에서 `Jr_Researcher`는 1라운드 초안에 포함되었던 저자 철회 프리프린트(`arXiv:2504.07640`)를 적발해 완전 배제하고 모델·지표 오귀속을 교정하여 총 75건의 검증된 정본 문헌(`sources.jsonl`)을 확정했으며, `Researcher_1`(SQLite 곱순서·LCWA PoC), `Researcher_3`(PGlite 45개 케이스 교차 검증), `Researcher_5`(PostgreSQL 16.2 + pySHACL + OWL2-RL 47개 케이스 자동 검증)가 합의 아키텍처의 모든 논리 경로를 실행 코드로 입증했다.

### 1.3 핵심 설계 가정 (High-Materiality Assumptions)

본 보고서의 아키텍처 권고는 다음 네 가지 명시적 전제 위에 서 있다. 첫째, 대상 KMS는 금융 수수료, 거래 자격, 약관, 인사·법무 규정처럼 **정량 수치·시간 조건의 정밀도와 무모순성이 최우선인 고신뢰 도메인**을 목표로 한다(단순 자유 산문 요약이 목적인 경우 GraphRAG나 Vector RAG가 더 경제적이다 [22, 63]). 둘째, 목표 관계형 엔진은 범위 타입(`DATERANGE`, `TSTZRANGE`), 배타 제약(`EXCLUDE USING gist`), 뷰 및 PL/pgSQL 함수를 지원하는 **PostgreSQL 15 이상**을 기준으로 한다 [62]. 셋째, 문서에 종료 시각 포함 여부가 명시되지 않은 시간 구간은 인접 세션 간 중복을 막기 위해 ISO/IEC SQL:2011 표준인 **반개구간 `[open, close)`**을 기본값으로 채택한다 [62]. 넷째, 목록 부재를 근거로 `"거래 불가"`를 단언하는 폐쇄 세계 부정 추론은 **인간 검수자가 완전성 범위(`completeness_approved_by`)를 승인한 정책 스냅샷 내부에서만 허용**하며, 미승인 또는 미수집 권역은 인식론적 미확인(`UNKNOWN_OUT_OF_SCOPE`)으로 응답한다 [70, 71].

---

## 2. Main Analysis (핵심 연구 결과)

### 2.1 Finding 1: 온톨로지 자동 구축(LLM4OL)의 현실과 "좋은 온톨로지"의 4계층 평가 체계

비정형 문서로부터 RDB를 구축하기에 앞서 온톨로지를 도입하는 근본 이유는, 온톨로지가 단순한 그래프 저장소가 아니라 **"이 도메인에 어떤 개체와 관계가 존재하며, 어떤 분류와 제약이 논리적으로 허용되는가"를 규정하는 정규 개념 명세(Conceptual Specification)**이기 때문이다 [1, 2]. 고전적 온톨로지 공학 방법론을 비교하면, BFO나 DOLCE 같은 상위 철학 범주에서 내려오는 하향식(Top-down)은 실무 정책 KMS에 과설계(over-engineering)를 유발하고, 반대로 문서 텍스트에서 용어를 군집화해 올라가는 순수 상향식(Bottom-up)은 추출 범위가 통제되지 않아 스키마 폭발을 낳는다 [32]. Grüninger와 Fox의 TOVE 방법론이 정립한 **역량 질문 주도 중간 출발(Competency-Question-driven Middle-out) 방식**은 시스템이 반드시 답해야 하는 목표 질의 집합(CQ)으로 스키마의 경계를 먼저 고정하고, 이를 만족하는 최소·충분 개념과 공리를 정의하므로 Docs-to-RDB KMS에 가장 부합한다 [2].

2023년 이후 대규모 언어 모델(LLM)을 온톨로지 공학에 결합한 **LLMs4OL(Large Language Models for Ontology Learning)** 연구 흐름은 이 구축 비용을 극적으로 낮추었으나, 동시에 LLM 단독 자동화의 명확한 한계선도 실증했다 [6, 26, 27]. Babaei Giglou 등이 ISWC 2023에서 정식화하고 [6] ISWC 2024 제1회 챌린지(14명 참가자, 272건 제출, 8개 최종 연구팀) [26] 및 ISWC 2025 제2회 챌린지(11개 채택 연구팀, 4대 과제군)로 확장한 벤치마크 결과에 따르면 [27], 과제별 최고 성능에는 뚜렷한 단층이 존재한다. 2025년 챌린지 공식 리더보드(표 3)에서 개별 하위 과제 기준 최고 F1은 **Task B 용어 유형화(Term Typing, B1)에서 `0.9425`**, **Task A 텍스트-온톨로지 용어·타입 추출(Text2Onto, A2.2)에서 `0.8308`**에 달한 반면, **Task C 분류 계층 발견(Types Taxonomy, C2)은 `0.6621`**, **Task D 비분류 관계 추출(Non-Taxonomic Relation Extraction, D1)은 `0.6263`**에 그쳤고 전체 참여 시스템의 영역 평균(예: SBU-NLP 평균 F1 `0.3741`)은 더욱 낮았다 [27]. 2024년 챌린지에서도 WordNet few-shot 용어 유형화(A.1)는 최고 F1 `0.9938`을 기록했으나 의료 도메인 UMLS 비분류 관계 추출(C.1)은 `0.0783`으로 급락했다 [26].

이러한 정량적 격차는 최근 스키마 유도 및 대화형 온톨로지 공학 문헌에서도 일관되게 교차 검증된다. Bai 등이 ACL 2026에서 발표한 **AutoSchemaKG**는 사전 스키마 없이 5,000만 건 이상의 문서로부터 9억 개 이상의 노드와 59억 개 엣지를 가진 ATLAS 지식그래프를 구축하며 추출 정밀도 95% 초과 및 인간 스키마와의 의미 정렬 92%를 보고했으나, 이는 웹 규모 개방형 탐색에 최적화된 것이지 엄격한 폐쇄성과 무결성이 요구되는 기업 정책 스키마를 무검수로 대체할 수 없음을 보여준다 [32]. 마찬가지로 사용자 스토리에서 CQ를 대화형으로 도출하는 **OntoChat**(ESWC 2024) [30]과, 10개 온톨로지·100개 CQ·29개 사용자 스토리에서 CQ별 생성(`Memoryless CQbyCQ`)과 온톨로지 설계 패턴 주입(`Ontogenia`)을 비교한 Lippolis 등의 실험(2025) 역시 LLM 초안이 모델링 속도를 높이지만 빈번한 공리 오류 때문에 전문가 검수가 필수임을 확인했다 [31]. 따라서 실무 파이프라인의 정답은 **TBox(개념·관계 스키마)는 CQ 주도 신경-기호 루프(LLM 초안 제안 → OWL 추론기·SHACL·OOPS! 자동 검증 → 인간 승인)로 고정**하고 [8, 29, 35], **ABox(문서 내 사실 인스턴스)는 LinkML/JSON 스키마에 재귀 질의하고 표준 식별자에 그라운딩하는 SPIRES(OntoGPT) 방식으로 자동 추출**하는 역할 분담이다 [7, 66].

사용자가 제기한 *"좋은 온톨로지라는 건 기준이 애매하지 않은가, 현재 어떻게 평가되고 있는가?"*라는 질문에 대해, 현대 온톨로지 공학은 단일 점수의 환상을 버리고 **4계층 다면 품질 평가 체계(4-Layer Ontology Quality Gate)**로 수렴했다 [1, 3, 4, 36].

| 평가 계층 | 핵심 검증 질문 | 대표 프레임워크 및 문헌 | 측정 방식 및 지표 | 본 KMS 파이프라인 적용 역할 |
| :--- | :--- | :--- | :--- | :--- |
| **L1. 존재론적·개념적 정합성** | 분류(`is-a`)와 부분(`partOf`), 실체와 역할의 구분이 철학·논리적으로 정합한가? | **OntoClean** (Guarino & Welty, 2002) [1] | 메타속성(`+R/~R`, `+I`, `+U`, `+D`) 제약 위반 건수 | 잘못된 하위 클래스 설계가 RDB 테이블 구조와 상속 조인을 오염시키는 현상 원천 방지 |
| **L2. 구조적·기호학적 균형** | 스키마의 관계 풍부도, 계층 깊이, 응집도 및 명명 명확성이 균형 잡혔는가? | **OntoQA** [5], **OQuaRE** (ISO 25000 기반) [3], **Burton-Jones Semiotic Suite** [33] | RR(관계 풍부도), IR(상속 풍부도), AR(속성 풍부도), 기호학 4대 영역 점수 | 과도한 수직 계층화나 고아 클래스 등 구조적 이상 징후를 포착하는 진단 대시보드 |
| **L3. 자동 결함 탐지 (Linting)** | 도메인/레인지 누락, 상호배타성(`disjointWith`) 누락, 순환 등 흔한 실수가 없는가? | **OOPS!** (Poveda-Villalón et al., 2014 / 현행 카탈로그) [4, 28, 29] | 41개 결함(`P01–P41`, 33개 자동 검사)의 Critical / Important / Minor 건수 | CI/CD 자동 게이트 (**Critical 결함 0건** 미충족 시 RDB DDL 컴파일 차단) |
| **L4. 기능 및 외재적 과업 적합성** | 목표 역량 질문(CQ)과 하위 Text-to-SQL 질의에 정확하고 완전하게 답하는가? | **TOVE CQ** [2], **OE-Assist** (1,393 CQ) [36], **CQ4OE** [37], **Enterprise SQL-KG QA** [38, 39] | 긍정/부정 `CQ Pass Rate`(100% 목표) 및 하위 **Text-to-SQL Execution Accuracy(EX)** | **최종 Go/No-Go KPI** (L1~L3는 L4 실패 원인을 진단하는 선행 방어선으로 작동) |

이 4계층 체계가 왜 실용적인지는 본 시나리오에 **L1 OntoClean** [1]과 **L3 OOPS!** [4, 28]를 적용해 보면 즉시 드러난다. 초보 설계자나 순진한 LLM은 문서 C(*"거래 가능한 유럽 국가는 프랑스, 독일, 영국"*)를 보고 흔히 `TradableCountry rdfs:subClassOf Country`라는 하위 클래스를 만들거나 `France rdfs:subClassOf Europe`으로 모델링한다. 그러나 OntoClean의 4대 메타속성—강직성(Rigidity: 모든 시점에 필연적인 본질인가 `+R` vs 상실 가능한 우연적 역할인가 `~R`), 동일성(`+I`), 단일성(`+U`), 외적 의존성(`+D`)—을 적용하면 두 설계 모두 심각한 결함임이 폭로된다 [1]. `Country`는 강직한 실체(`+R +I +U`)인 반면, `TradableCountry`는 증권사 정책 문서에 외적으로 의존(`+D`)하며 정책 개정 시 언제든 자격을 잃을 수 있는 반강직 역할(`~R`)이다. 이를 타입 계층으로 박아버리면 RDB에서 정책 변경이 개체 타입 마이그레이션으로 번지고 어느 문서·어느 시점에 허용되었는지 출처와 유효기간을 기록할 자리가 사라진다. 올바른 모델링은 `Country`를 강직 엔티티 테이블로 유지하고 거래 가능성을 `TradabilityPolicy`와 `Country` 사이의 관계로 분리하는 것이다. 마찬가지로 `프랑스`와 `유럽`은 둘 다 단일체(`+U`)인 지리 개체이므로 분류 포섭(`subClassOf`)이 아니라 이행적 부분-전체 관계(`kms:partOf`, `owl:TransitiveProperty`)로 모델링하고 `Region owl:disjointWith Country`(OOPS! `P10` 상호배타성 누락 방지 [4, 28])를 선언해야 RDB 계층 조인이 오염되지 않는다.

나아가 L4 기능 평가에서는 OE-Assist(1,393개 CQ 및 19명 사용자 연구에서 부정확한 LLM 검증 조언이 오히려 인간 엔지니어의 판정 정확도를 떨어뜨릴 수 있음을 경고) [36]와 CQ-공리 간 명시적 추적성을 제공하는 CQ4OE 벤치마크 [37]의 교훈을 반영하여, 모든 목표 CQ를 결정론적 SQL 테스트 스위트로 고정해야 한다. 특히 Sequeda 등의 보험 엔터프라이즈 벤치마크(43개 문항에서 GPT-4 zero-shot 정확도가 원시 SQL `16.7%`에서 온톨로지·매핑 기반 KG `54.2%`로 상승) [38]와 Allemang & Sequeda의 후속 연구(온톨로지 도메인/레인지 규칙 기반 쿼리 검증·수정을 결합해 `72.55%` 정답 달성) [39]는 단일 도메인 실험이라는 한계에도 불구하고 **온톨로지의 품질이 곧 하위 질의응답의 외재적 정확도로 직결되며 측정 가능함**을 실증한다.

---

### 2.2 Finding 2: 비정형 문서의 RDB화(Docs-to-RDB), 스키마 딜레마 해소 및 점진적 스키마 진화

사용자가 문서 A를 두고 제기한 *"RDB화 시키면 `{"주식거래 수수료": {"유럽": "5.4%", "한국": "3.2%"}}`가 좋을지, `{"유럽": {"주식거래 수수료": "5.4%"}}`가 좋을지 기준이 필요하다"*는 고민은 데이터베이스 역사에서 계층형(Hierarchical) 모델이 관계형(Relational) 모델로 대체된 핵심 이유를 정확히 관통한다 [67]. 두 표현은 사실 RDB가 아니라 **중첩 Key-Value(또는 JSON 문서) 트리**다. 전자는 속성(`주식거래 수수료`)을 루트 키로 삼아 *"모든 지역의 수수료 비교"*에는 빠르지만 *"유럽에 관한 수수료·거래시간·허용국가를 한 번에 조회"*할 때 모든 속성 트리를 풀스캔해야 한다. 반대로 후자는 엔티티(`유럽`)를 루트 키로 삼아 유럽 단건 조회에는 유리하지만 *"수수료가 4% 이하인 모든 시장 조회"*에서 전체 엔티티를 순회해야 하는 **접근 경로 편향(Access-Path Bias)**에 갇힌다.

Codd(1970)의 관계형 모델은 데이터를 특정 방향의 포인터나 중첩 트리에 가두지 않고 대칭적인 $n$-항 릴레이션(테이블) `fee_policy(fee_id, scope_id, asset_class, fee_pct, valid_during)`의 튜플로 표현함으로써 이 딜레마를 근원적으로 해소한다 [67]. 이 제3정규형(3NF) 테이블 위에 `(asset_class, scope_id)`와 `(scope_id, asset_class)` 두 개의 복합 B-Tree 인덱스를 선언하면 속성 중심 질의와 엔티티 중심 질의가 **모두 $O(\log N)$**으로 대칭 가속되며, 사용자가 예시로 든 두 가지 JSON 구조는 물리 저장 방식이 아니라 SQL 집계 뷰(`jsonb_object_agg`)를 통한 출력 투영으로 언제든 동시에 생성할 수 있다.

비정형 문서 기반 KMS를 위한 물리 RDB 스키마를 설계할 때 흔히 유혹에 빠지는 대안은 스키마 변경 없이 어떤 문서 속성이든 담을 수 있는 **EAV(Entity-Attribute-Value)** 모델이나 단일 다형성 테이블(`policy_facts`에 `numeric_value`, `bool_value`, `time_window TEXT`를 모두 nullable로 두는 구조)이다. 그러나 Nadkarni 등(1999)이 분석한 바와 같이 EAV는 $k$개 속성을 동시에 조건 검색할 때 $k$-중 자기 조인(Self-Join) 폭증과 문자열 형변환으로 쿼리 옵티마이저 성능을 급격히 저하시키며 [47], Text-to-SQL 환경에서는 비즈니스 개념이 테이블·컬럼명이 아닌 데이터 문자열 값으로 숨겨져 LLM의 스키마 링킹 정확도를 무너뜨린다 [38, 43]. 반면 순수 도메인별 분리 테이블(`fee_policy`, `trading_hours_policy`, `tradability_policy`)만 두면, 모든 정책에 공통으로 적용되어야 하는 Bitemporal 이력 관리, W3C PROV-O 출처 외래키(FK), 규칙 간 우선순위(`rule_precedence`), 충돌 격리 큐(`conflict_queue`)의 참조 무결성이 다형성 문자열(`target_table + target_id`)로 파편화된다는 약점이 2라운드 `Researcher_1 × Researcher_4` 토론에서 규명되었다.

이에 따라 본 연구팀이 도출한 최적 물리 설계는 **클래스 테이블 상속(Class Table Inheritance) 기반 4요소 하이브리드 아키텍처**다 [48, 62, 68].
1. **공통 거버넌스 슈퍼타입 헤더(`policy_assertion`):** 모든 정책 단언의 공통 정체성, 다축 적용 범위(`geo_scope_id`, `asset_scope_id`, `tier_scope_id`), SQL:2011 Bitemporal 유효기간(`valid_period DATERANGE`) 및 시스템 기록기간(`tx_period TSTZRANGE`), 원문 스팬 외래키(`source_span_id FK`), 그리고 동기 충돌을 원천 차단하는 `EXCLUDE USING gist` 제약을 단일 지점에서 강제한다 [9, 62].
2. **강타입 도메인 서브타입 테이블(`fee_value`, `trading_window_value`, `tradability_member`):** Vyšniauskas와 Nemuraitė(2006)의 OWL-to-RDB 컴파일 규칙에 따라 [68], `1:1` 식별 외래키로 연결된 서브타입 테이블에서 `NUMERIC(6,4) NOT NULL CHECK (fee_pct BETWEEN 0 AND 100)`, `TIME NOT NULL` 등 `NULL` 없는 엄격한 도메인 무결성을 보장한다.
3. **반사·이행 폐포 테이블(`scope_closure`):** `한국`(Country)과 `유럽`(Region)을 `market_scope` 슈퍼타입으로 묶고 `(ancestor_id, descendant_id, depth)`를 사전 구체화하여 재귀 CTE 없이 단일 인덱스 조인으로 계층 상속을 처리한다.
4. **타입화된 정책 수정자(`policy_fee_modifier`) 및 잔여 조건(`claim_condition`):** 국가별 최소 수수료·금융거래세·인지세 등 부가 과금 규칙과 비정형 단서 조항(`"단, 공휴일 제외"`)을 스키마 변경 없이 강타입으로 수용한다 [48].

비정형 문서 코퍼스로부터 이러한 RDB 인스턴스를 자동 추출·적재하는 **Docs-to-RDB 기술 트렌드(2022–2026)**는 세 단계의 패러다임 도약을 거쳤다. 1세대인 Wu 등의 **Text-to-Table**(ACL 2022)은 정보 추출을 표→텍스트의 역방향 Seq2Seq 생성으로 정식화하고 표 구조 제약과 관계 임베딩을 도입해 RotoWire(BART-large 제안법 기준 Team `86.31`, Player `86.83` F1)와 E2E(`97.90` F1)에서 가능성을 열었으며 [10], 이후 사용자 지시문 기반 **ODIE**(EMNLP 2023) [40]와 행·열 순열 디코딩으로 누적 오류를 줄인 **STable**(EACL 2024) [41], 자연어 요구사항에서 다중 에이전트로 정규화 DDL을 합성하는 **Text2Schema / SchemaAgent**(2025) [42]로 발전했다. 그러나 단일 문서를 넘어 수만 건의 이기종 문서를 처리하는 2·3세대 데이터베이스 시스템 연구는 **비용-정확도 최적화와 에이전트 검증**에 집중한다. 스탠퍼드의 **EVAPORATE**(PVLDB 2023)는 소량 표본으로 스키마를 유도한 뒤 LLM이 다수의 파이썬 추출 함수를 합성하고 약지도 학습으로 앙상블하는 `Evaporate-Code+`를 통해 16개 평가 설정에서 LLM이 직접 읽는 문서 수를 **1/110로 줄이면서도** 직접 프롬프팅(`Evaporate-Direct`) 대비 평균 **+10.1 F1 점수(18%) 향상**을 달성했다 [11]. 이어 MIT의 **Palimpzest**(CIDR 2025)는 선언적 AI 연산자와 비용 기반 옵티마이저로 GPT-4 기준 계획 대비 평균 **실행시간 67.5%, 비용 65.7% 절감 및 F1 +6% 개선**을 입증했고 [14], 스탠퍼드·버클리의 **LOTUS**(PVLDB 2025)는 프록시-오라클 근사를 통해 통계적 정확도 보장을 유지하며 개별 시맨틱 연산자를 최대 1,000배(전체 파이프라인 최고 품질 기준선 대비 최대 3.6배) 가속했다 [13]. 특히 정책 문서처럼 미묘한 단서 조항 누락이 치명적인 영역에서는 UC 버클리의 **DocETL**(PVLDB 2025)이 도입한 에이전트 쿼리 재작성—반복 자기 비평 추출(`gleaning`)과 다중 문서 엔티티 병합(`resolve`)—이 기준선 대비 **21~80%의 상대 정확도 개선**을 기록하며 핵심 아키텍처로 자리 잡았다 [12]. 문서 A(`"유럽 내"`), B(`"유럽"`), C(`"유럽 국가"`)의 표면 표현 파편화는 개방 추출 후 문맥 정의를 생성해 정규 스키마에 정렬하는 **EDC**(EMNLP 2024, WebNLG GPT-4 Partial F1 `0.783`) [44], 파운데이션 모델 기반 엔티티 매칭(Narayan et al. PVLDB 2022; Peeters et al. EDBT 2025 — 미세조정 Llama 3.1 전이 F1 `82.35%`) [45, 46], 그리고 문법 제약 디코딩(Outlines) [66]을 결합해 단일 정규 식별자(`SCOPE:EU`)로 무손실 통합한다.

마지막으로 1,001번째 신규 문서가 기존 스키마에 없던 속성(예: *"독일 주식거래 최소 수수료 5유로"*)을 도입할 때의 **스키마 진화(Schema Evolution)** 문제를 해결해야 한다. 2라운드 토론에서 밝혀졌듯 *"출현 빈도 5% 이상일 때 정식 컬럼으로 승격"*하는 단순 규칙은 50개 거래국 중 1개국(2%)에만 존재하는 치명적 과금·규제 예외를 영구히 `JSONB`에 방치하여 Text-to-SQL 사각지대를 만든다(**2% 희귀 예외의 역설**). 따라서 본 아키텍처는 ① 과금·세금·자격 예외는 즉시 `policy_fee_modifier` 정규 테이블과 `claim_condition` 플래그(`has_unmodeled_condition = TRUE`)로 노출하고, ② 비정형 확장 속성은 Oracle의 **JSON DataGuide**(Liu et al., SIGMOD 2016) 방식 메타데이터 레지스트리(`policy_extension_registry`)에 키·타입·단위를 강제 등록하며 [48], ③ 정식 컬럼·클래스 승격은 출현 빈도가 아니라 **기대 오답 손실 감소 가치가 재추출·유지보수 비용의 두 배를 넘는 경제성·CQ 기준($V_k = \tau_k Q \Delta e_k L \ge 2 M_k$)**으로 판정한 뒤 **PRISM / PRISM++**(Curino et al., PVLDB 2008/2010, VLDBJ 2013)의 스키마 변경 연산자(SMO)와 뷰 재작성으로 하위 쿼리 호환성을 유지하며 진화시킨다 [51, 52, 53].

---

### 2.3 Finding 3: 폐쇄 세계의 함정(Closed-World Trap) 극복 — OWL2(OWA) + SHACL + 패턴 기반 LCWA 4치 인식론적 모델

본 연구에서 가장 깊이 있는 이론적·실무적 돌파구가 도출된 영역은 `"저 스위스 거래하고 싶은데요?"`라는 부정 추론 질의와 `"저 일본(또는 한국) 거래하고 싶은데요?"`라는 미수집 영역 질의를 동시에 정확히 처리하는 **개방 세계 가정(OWA) 대 폐쇄 세계 가정(CWA)의 정합적 통합**이다 [8, 34, 69, 71].

먼저 순수 시맨틱 웹 표준인 **OWL 2**(W3C Recommendation 2012)는 웹 환경의 분산성을 전제로 **개방 세계 가정(OWA)**과 **고유 이름 가정(Unique Name Assumption, UNA) 부재**를 채택한다 [65]. 따라서 문서 C로부터 `allowsCountry(EuropePolicy, France)`, `Germany`, `UK` 세 개의 트리플을 단언하더라도, OWL 추론기는 `Switzerland`가 목록에 없다는 사실로부터 거래 불가를 연역하지 못하고 *"아직 알려지지 않았음(Unknown)"*만 반환한다. Tao 등이 AAAI 2010(*Integrity Constraints in OWL*)에서 증명했듯, CWA 데이터베이스에서는 무결성 위반이 되어야 할 누락이 순수 OWL 공리 아래에서는 *"어떤 미지의 허용 국가가 존재할 것이다"*라는 원치 않는 존재 추론으로 둔갑한다 [34]. `owl:oneOf` 열거형과 모든 국가 쌍에 대한 `owl:differentFrom`을 수동 선언해 닫는 우회법은 개체 수의 제곱($O(N^2)$)으로 공리가 폭증하고 경량 추론 프로파일(OWL 2 QL/RL)을 이탈하게 만든다 [65]. 이에 따라 현대 온톨로지 아키텍처는 용어와 계층 추론은 OWL 2 TBox에 맡기고, 데이터 그래프의 폐쇄적 제약 검사는 **W3C SHACL(Shapes Constraint Language, 2017)**로 분리한다 [8].

그러나 **단순히 RDB로 내려와 전역 폐쇄 세계 가정(Global CWA)을 적용하면 정반대의 치명적 오답인 '폐쇄 세계의 함정(Closed-World Trap)'이 발생한다.** 본 연구팀의 1라운드 초기 SQL 초안들을 교차 검증한 결과, `SELECT EXISTS (SELECT 1 FROM policy_allowed_country ...)`나 `NOT EXISTS`에 의존하는 이진(Boolean) SQL은 유럽 문서 C에 없는 **스위스(`CH`)**에 대해 `FALSE`(거래 불가, 정답)를 반환하는 동시에, 아직 아시아 정책 문서가 단 한 장도 적재되지 않은 **일본(`JP`)**이나 수수료(`3.2%`, 문서 A)만 적재되고 거래 가능 여부는 언급된 적 없는 **한국(`KR`)**에 대해서도 똑같이 **`FALSE`(거래 불가, 치명적 오답!)**를 반환함이 `Researcher_1`과 `Researcher_5`의 독립 PoC 실행에서 동시에 확인되었다. 금융·정책 KMS에서 *"규정상 거래가 금지됨"*과 *"해당 권역의 문서가 아직 시스템에 적재되지 않았음"*을 구분하지 못하고 고객에게 거짓 거절 안내를 내보내는 것은 심각한 컴플라이언스 사고다.

이 딜레마의 정규 해법은 Etzioni 등(KR 1994 / AIJ 1997)이 제안하고 [69] Cortés-Calabuig 등(AAAI 2007)이 데이터베이스 이론으로 정식화한 **국소 폐쇄 세계 가정(Local Closed-World Assumption, LCWA)**과 [70], Razniewski & Nutt(PVLDB 2011) 및 Darari 등(ISWC 2013)이 확립한 **패턴 단위 완전성 진술(Completeness Statements)**이다 [71, 72]. 여기서 2라운드 토론(`Researcher_1`)이 밝혀낸 결정적 기술 디테일이 있다. 대규모 지식그래프 학습에서 흔히 쓰이는 Knowledge Vault(Dong et al., KDD 2014)의 주어 중심 LCWA나 AMIE(Galárraga et al., WWW 2013)의 부분 완전성 가정(Partial Completeness Assumption, PCA)은 *"주어 $s$와 술어 $p$에 대해 알려진 목적어가 1개 이상 존재할 때만 $(s, p)$를 닫는다"*는 규칙을 쓴다 [60, 73]. 만약 이 규칙을 그대로 적용해 국가(`Switzerland`)를 주어로 잡으면, 스위스는 거래 허용 사실이 0개이므로 닫히지 않고 `UNKNOWN`이 되어 버린다! 문서 C가 실제로 닫은 키는 개별 국가 주어가 아니라 **목록 소유자 컨테이너 패턴**인 `(predicate = ELIGIBILITY, geo_window = REGION:EUROPE, asset_window = EQUITY)`다 [71, 72].

따라서 본 KMS는 완전성 메타데이터를 다음 세 가지 엄격한 원칙으로 모델링한다.
1. **목록 소유자 패턴 기반 `coverage_statement` 테이블:** 문서 C가 적재될 때, 개별 허용 행(`FR`, `DE`, `GB`)과는 별도로 `coverage_statement(predicate='ELIGIBILITY', geo_window='EU', asset_window='EQUITY', valid_period, exhaustive_cue='EXHAUSTIVE', completeness_approved_by)`에 *"유럽 주식 거래 가능 국가 집합이 이 기간에 완전 열거되었음"*을 Bitemporal 배타 제약과 함께 기록한다 [62, 71].
2. **인간 승인 가드(`completeness_approved_by`):** 자연어 문장 *"거래 가능한 유럽 국가는 프랑스, 독일, 영국 입니다"*가 완전 열거인지 단순 예시 나열인지는 어휘 단서(`~만`, `~에 한함` vs `~ 등`)에 좌우된다. LLM 추출기가 단독으로 `is_exhaustive = TRUE`를 추론해 타 국가를 거래 금지로 승격시키는 위험을 막기 위해, 인간 검수자의 승인이 없는 완전성 후보는 `UNKNOWN_UNAPPROVED` 상태로 격리한다(`Researcher_5` PoC v2 검증 완료).
3. **SQL `NULL`에 의존하지 않는 명시적 다치 인식론적 판정(`ENUM`):** SQL의 기본 3치 논리(`NULL`)는 조인이나 `NOT IN` 연산 중 의도치 않게 증발하므로, 자격 판정 함수는 명시적 열거형 상태를 반환해야 한다.

| 질의 대상 국가 | 카탈로그 소속 권역 | 명시적 허용/금지 사실 | 조상 권역 `coverage_statement` | 최종 인식론적 판정 (`tradability_status`) | KMS 표준 응답 의미 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **프랑스 (`FR`)** | `EU` (`depth=1`) | `allow(EU_Policy, FR)` 존재 | `EU` 완전 승인됨 | **`TRADABLE` (`TRUE_EXPLICIT`)** | 문서 C에 의거 거래 가능 국가임 |
| **스위스 (`CH`)** | `EU` (`depth=1`) | 사실 없음 | `EU` 완전 승인됨 (`EXHAUSTIVE`) | **`NOT_TRADABLE` (`FALSE_BY_CLOSURE`)** | 유럽 권역 허용 목록(문서 C: 프랑스·독일·영국)에서 제외되어 거래 불가 |
| **한국 (`KR`)** | `APAC` (`depth=1`) | 자격 사실 없음 (수수료 `3.2%`만 존재) | `APAC` 완전성 진술 없음 | **`UNKNOWN_OUT_OF_SCOPE`** | 수수료(`3.2%`, 문서 A) 규정은 확인되나 거래 가능 여부 문서는 미등록 상태임 |
| **일본 (`JP`)** | `APAC` (`depth=1`) | 사실 없음 | `APAC` 완전성 진술 없음 | **`UNKNOWN_OUT_OF_SCOPE`** | 아시아·일본 권역 거래 정책 문서가 아직 KMS에 수집되지 않았음 |
| **미등재 지명** | 별칭 매칭 실패 | — | — | **`UNKNOWN_ENTITY`** | 국가/시장 식별 불가 — 정확한 국가명 확인 요청 |

또한 이 LCWA 구조는 뛰어난 **캐시 단조성(Monotonicity outside closed windows)**을 제공한다 [69, 71]. 추후 아시아 정책 문서가 새로 적재되면 `일본`의 상태는 `UNKNOWN_OUT_OF_SCOPE`에서 `TRADABLE` 또는 `NOT_TRADABLE`로 지식이 확장될 뿐 기존 유럽 국가들의 확정 판정을 뒤집지 않으며, 반대로 이미 닫힌 `EU` 창 내부에 *"스위스 신규 거래 개시"* 문서가 유입되면 기존 `coverage_statement`와의 정합성 검사가 즉시 트리거되어 정책 스냅샷 버전 개정을 강제한다 [71].

---

### 2.4 Finding 4: 다축 계층 상속(Defeasible Inheritance), 6분류 적재 충돌 방지 게이트 및 W3C PROV-O 출처 추적

사용자가 기대한 핵심 장점인 **"지식의 충돌을 미연에 방지"**하는 기능은 기존 Vector RAG나 스키마리스 그래프 RAG가 구조적으로 제공할 수 없는 Ontology-RDB KMS만의 독보적 강점이다 [24, 58, 63]. Xu 등의 EMNLP 2024 서베이가 정립했듯 RAG 환경에서 상충하는 문서 청크들이 동시에 검색되어 프롬프트에 주입되면 **문맥 간 충돌(Inter-Context Conflict)**이 발생하며 [24], Su 등의 NeurIPS 2024 대규모 벤치마크 **ConflictBank**(745만 개 근거 쌍, 55만 개 QA, 12개 LLM 평가)는 시간적 불일치와 의미 분기 앞에서 최신 LLM들이 일관성 없이 환각하거나 편향된 선택을 내림을 입증했다 [58]. 즉, 지식 충돌을 **질의 시점(Query-Time)**에 LLM에게 떠넘기지 않고 **적재 시점(Ingestion-Time)**에 기호적·관계형 제약으로 원천 차단해야 한다.

이를 위해 본 연구는 먼저 **"예외(Override)와 진짜 모순(Conflict)을 어떻게 구별할 것인가"**라는 비단조 추론(Non-monotonic Reasoning) 문제를 해결했다. 예를 들어 문서 A가 *"유럽 수수료 5.4%"*를 선언한 뒤 문서 D가 *"영국 특별 우대 수수료 4.2%"*를 선언하면, 이는 모순이 아니라 하위 범위가 상위 기본값을 덮어쓰는 정상적인 **계층적 특수성 오버라이드**다. Casini와 Straccia(JAIR 2013)의 **Defeasible Inheritance-Based Description Logics**는 전통적 합리적 폐포(Rational Closure)가 예외 하위 클래스에서 충돌하지 않는 일반 속성(예: 유럽 공통 거래시간 `23:00-03:00`)의 상속까지 막아버리는 '익사 효과(Drowning Effect)'를 극복하고 충돌 속성(수수료)만 국소 오버라이드하는 이론적 기반을 제공한다 [59].

그러나 2라운드 토론과 `Researcher_1`·`Researcher_5`의 결함 주입 실험(Probe)은 단순한 `ORDER BY depth ASC LIMIT 1` SQL 구현이 두 가지 실무 상황에서 **조용한 오답(Silent Wrong Override)**을 낸다는 사실을 밝혀냈다. 첫째, 한 국가가 동일 깊이(`depth=1`)의 두 상위 권역에 동시에 속하는 **다중 부모 DAG**(예: 프랑스가 `EU` 수수료 `5.4%`와 `솅겐 협약권` 수수료 `3.0%`에 동시 소속)에서 `LIMIT 1`은 아무 경고 없이 물리 스캔 순서상 첫 번째 값 하나만 반환한다(`Researcher_5` PROBE 재현). 둘째, 지리 계층 외에 자산 유형과 고객 등급이 함께 작동하는 **직교 다축 계층(`Geo × Asset × Tier`)**에서 `영국 일반 주식 4.2%`(`d_geo=0, d_tier=1`)와 `전세계 VIP 주식 2.5%`(`d_geo=2, d_tier=0`)가 동시에 매칭될 때, 지리 깊이만 정렬하는 쿼리는 VIP 우대 규칙을 조용히 무시한다(`Researcher_1` SQLite PoC 재현). 다축 깊이 벡터 $\vec{d} = (d_{\text{geo}}, d_{\text{asset}}, d_{\text{tier}})$는 전순서(total order)가 아니라 **곱순서 부분순서(Product Partial Order)**이기 때문이다.

이에 대한 본 연구의 합의 해법은 **3단계 결정론적 우선순위 해소 엔진**이다.
1. **곱순서 파레토 지배(Pareto Dominance) 제거:** 모든 축에서 같거나 더 구체적이고 최소 한 축에서 엄격히 더 구체적인 규칙($\forall k, d_k(r_1) \le d_k(r_2) \land \exists k, d_k(r_1) < d_k(r_2)$)이 일반 규칙을 지배하여 제거한다(`영국 4.2%`가 `유럽 5.4%`를 지배).
2. **비순환 우위 관계(Acyclic Superiority Relation, `>`):** Antoniou 등(ACM TOCL 2001)의 Defeasible Logic에 기반하여 [74], 파레토 프런티어에 2개 이상의 비교 불가 규칙이 남을 때는 문서 근거(`source_span_id`)가 달린 명시적 우위 테이블 `rule_precedence(winner_rule_id, loser_rule_id)`(예: *"VIP 우대 요율은 국가별 기본 요율에 우선한다"*)로만 승자를 결정한다.
3. **적재 드라이런 동률 차단(`TIE_BLOCKED`) 및 `CONFLICT_TIE` 격리:** 우위 선언 없이 동률이나 다축 교차 모순을 유발하는 신규 규칙은 적재 트랜잭션의 `SAVEPOINT` 드라이런 단계에서 `fn_policy_ties()`가 즉시 포착해 롤백·격리하며, 질의 시점에도 임의의 `LIMIT 1` 대신 `rank() OVER (...)` 집합의 고유값 개수를 세어 2개 이상이면 값을 `NULL`로 마스킹하고 `AMBIGUOUS_POLICY`를 반환한다(`Researcher_5` PoC v2 47/47 검증).

나아가 `Researcher_5`의 PoC 실험은 PostgreSQL의 `EXCLUDE USING gist` 배타 제약이 **"값이 다른 모순 문서(문서 E: 유럽 4.9%)"뿐만 아니라 "동일한 사실을 재확인해 주는 독립 지지 문서(문서 A2: 유럽 5.4%)"까지 기간 겹침(`23P01`)으로 거부한다**는 중요한 운영 디테일을 드러냈다. 또한 LLM이 문서 D(*"영국 4.2%"*)의 엔티티를 실수로 독일(`DE`)에 잘못 매핑하면 모든 OWL·SHACL·DB 배타 제약을 통과한 채 독일과 영국의 수수료를 동시에 오염시키는 **오링크 무결성 통과 버그**가 재현되었다. 이를 모두 방어하기 위해 완성된 **6분류 Symbolic Gatekeeper 적재 파이프라인**은 다음과 같다.

```
[신규 문서 스팬 추출 후보]
   │
   ├─▶ (Gate 0) 원문 스팬 왕복 함의 검증 (Span Round-Trip Entailment / NLI)
   │      └─ 추출된 수치·시간 리터럴과 엔티티 별칭이 원문 스팬 내 실제로 호응하는지 검증
   │         (불일치 시 ENTAILMENT_FAIL로 DB 진입 전 즉시 격리 -> 영국/독일 오링크 원천 차단!)
   │
   ├─▶ (Gate 1) SHACL 형태·범위·출처 필수 검증 + SAVEPOINT 내 다축 동률 드라이런(fn_policy_ties)
   │
   └─▶ (Gate 2) 기존 활성 규칙과의 Bitemporal / 조건 교차 6분류 라우팅:
          ① NEW (신규 사실) ──────────────▶ 정책 행 INSERT + claim_provenance(role='PRIMARY')
          ② IDEMPOTENT_REPLAY (동일 스팬) ─▶ 중복 적재 무시 (멱등성 보장)
          ③ CORROBORATION (동일 값·타 문서)▶ 정책 행 추가 없이 claim_provenance(role='CORROBORATION')만 추가!
                                            (Dong et al. 2009 복사 왜곡 방지를 위해 origin_group별 독립 출처 수 집계)
          ④ SPECIFICITY_OVERRIDE (하위 계층)▶ 상위 행 유지 + 하위 행 공존 INSERT (파레토 지배로 질의 시 자동 우선)
          ⑤ TEMPORAL_SUPERSEDE (개정 문서) ─▶ SQL:2011 Bitemporal: 기존 행 valid_period 마감 + 신규 행 INSERT
          ⑥ TRUE_CONTRADICTION / RANGE_REVIEW / CONDITIONAL_PARTITION
                                          ─▶ PostgreSQL EXCLUDE 제약 방어 + conflict_queue 격리
                                            (TruthFinder식 문서 권위 등급 비교 또는 조건 차원 확장 HITL 승인)
```

이 파이프라인 위에서 비정형 원본 문서와 정형 RDB는 **W3C PROV-O**(Lebo et al., 2013) 표준을 매핑한 `document_registry`(`prov:Entity`), `document_spans`, `extraction_activities`(`prov:Activity`), `claim_provenance`(`prov:wasDerivedFrom`) 테이블로 셀 단위까지 결합된다 [9]. 동시에 시간 축은 **SQL:2011 Bitemporal 모델**(Kulkarni & Michels, SIGMOD Record 2012)에 따라 현실 효력 기간(`valid_period`)과 시스템 기록 기간(`tx_period`)을 분리함으로써 *"2026년 3월 당시 유효했던 수수료"*와 *"개정 이후 현재 수수료"*를 모두 무손실 감사(Audit)할 수 있으며 [62], 출처 복사 탐지 이론(Dong et al., PVLDB 2009)과 진실 발견(Yin et al. TruthFinder, TKDE 2008; Rekatsinas et al. HoloClean, PVLDB 2017) 원리에 따라 미러 사본을 제외한 독립 출처 지지 수(`fee_independent_sources`)와 문서 권위 등급(`authority_rank`)을 정량 추적한다 [25, 61, 75].

---

### 2.5 Finding 5: 온톨로지 기반 Text-to-SQL, OBDA/시맨틱 계약, 그리고 KMS 질의 3대 실패 모드 해결

사용자가 구상한 *"타고타고 가서 정보를 엮어 답하는 Text-to-SQL"*이 실제 엔터프라이즈 환경에서 어느 정도의 난이도를 가지는지는 최근 벤치마크들이 냉정하게 보여준다. 깨끗한 학술 스키마를 다루던 Spider 1.0에서는 DIN-SQL(`85.3%`) [19]과 DAIL-SQL(`86.6%`) [56]이 인간 수준에 근접한 것처럼 보였으나, 33.4GB 규모의 실제 지저분한 값과 도메인 지식을 요구하는 **BIRD**(NeurIPS 2023, 12,751개 질의, 95개 DB)에서는 외부 도메인 지식(External Knowledge Evidence)이 주어지지 않을 때 GPT-4의 테스트 실행 정확도(EX)가 **`34.88%`**에 불과했고, 외부 도메인 근거를 주입했을 때 비로소 **`54.89%`(+20.01%p)**로 상승했다(인간 전문가 `92.96%`) [17]. 이후 다중 에이전트 분해·수정을 도입한 MAC-SQL(`59.59%`, COLING 2025) [55], 컨텍스트 값 검색과 스키마 선택기(토큰 약 1/5 절감) 및 단위 테스터를 결합한 **CHESS**(`71.10%`) [20], 다중 경로 추론과 쌍대 후보 선택기를 결합한 **CHASE-SQL**(`73.0%`, ICLR 2025) [21]이 성능을 끌어올렸지만, 1,000개 이상의 컬럼과 복잡한 비즈니스 워크플로를 요구하는 **Spider 2.0**(ICLR 2025, 632개 워크플로)에서는 `o1-preview` 기반 에이전트조차 성공률이 **`21.3%`**로 급락했다 [18].

이 벤치마크들이 가리키는 결론은 명확하다. **정규화된 원시 RDB 테이블들을 LLM에게 그대로 노출하고 매 질의마다 복잡한 계층 상속 조인, 시간 구간 수식, LCWA 완전성 판정을 SQL로 즉석 작성하게 두면 반드시 실패한다.** 대신 온톨로지의 도메인 의미와 추론 규칙을 데이터베이스와 LLM 사이의 **시맨틱 레이어(Semantic Layer / Semantic Contract)**로 컴파일해야 한다 [16, 38, 43, 54]. 실제로 Zhang, Miao, Wang(2026)은 반복 조인을 뷰로 캡슐화하는 스키마 추상화(`+A`), 워크로드 기반 분할(`+P`), 온톨로지 용어 정렬 명명(`+R`)만으로 BIRD-Union(Gemini 2.5-flash-lite BaseSQL 기준 `48.1% → 52.3%`, `+4.2%p`) 정확도를 개선했고 [43], Qing Ye(2026)는 DABStep 하드 스플릿에서 원시 스키마만 줄 때 대비 **검색 가능한 구조화 시맨틱 계약(Structured Semantic Contract)**을 제공했을 때 4개 모델의 정확도가 각각 **`13.9% → 55.1%`, `22.6% → 56.6%`, `22.9% → 68.4%`, `37.0% → 77.4%`**로 도약하며 컴파일된 뷰가 직접 커버하는 176개 과제의 정답을 완벽히 재현함을 보고했다 [54]. 또한 기존 RDB 위에 W3C **R2RML** 매핑을 선언해 가상 지식그래프(VKG)로 노출하고 SPARQL을 최적화된 SQL로 재작성하는 **Ontop**(Calvanese et al., SWJ 2017; Xiao et al., IJCAI 2018 / ISWC 2020 — BSBM 2억 트리플에서 시간당 40만 쿼리 이상 처리) [15, 16, 50, 57]은 사내에 SPARQL이나 RDF 온톨로지 소비자가 공존할 때 동일한 RDB 진실 공급원을 복제 없이 공유하는 표준 어댑터 역할을 수행한다.

본 연구팀은 2라운드 `Researcher_2 × Researcher_3 × Researcher_5`의 치열한 SQL 코드 대조를 통해, KMS 정책 질의에서 기존 Text-to-SQL이 무너지는 **3대 고유 실패 모드**와 그 완결된 SQL 해법을 확립했다.

1. **실패 모드 A — 부분 제약 위반에 의한 공집합 붕괴(Empty-Set Collapse):**
   사용자가 `"프랑스 22시에 거래하려는데 수수료 얼마임?"`이라고 물을 때, 일반 Text-to-SQL은 `WHERE country = 'FR' AND is_open_at('22:00') = TRUE`라는 필터 쿼리를 생성한다. `22:00`은 유럽 개장(`23:00`) 전이므로 이 쿼리는 **0개 행(`EMPTY`)**을 반환하고, LLM은 *"프랑스 수수료 정보를 찾을 수 없습니다"*라고 오답을 낸다. 해결책은 **투영-술어 분리(Projection-vs-Predicate Separation)**다. 엔티티 식별(`프랑스`)만 `WHERE`/`LEFT JOIN`에 두고, 시간 가능 여부(`is_open`)와 거래 자격 상태(`tradability_status`)는 `SELECT` 절의 **상태 평가 컬럼**으로 투영하여 단 1행 안에 `fee_pct_applicable = 5.4`, `tradability_status = 'TRADABLE'`, `is_open = FALSE`가 모두 보존되게 강제한다.

2. **실패 모드 B — 스위스 `5.4%` 수수료 누출 대 한국 `3.2%` 수수료 증발 딜레마:**
   2라운드에서 발견된 가장 정교한 버그다. 만약 시맨틱 뷰가 `scope_closure`를 따라 유럽의 `5.4%`를 모든 유럽 소속 국가에 무조건 상속 노출하면(`Researcher_2` 1라운드 초안), 거래 불가 국가인 `스위스` 행에도 `5.4%`가 채워져 `"스위스 수수료 얼마야?"`라는 단순 조회에서 *"스위스 수수료는 5.4%입니다"*라는 규제 위반 환각이 누출된다. 반대로 이를 막겠다고 `CASE WHEN is_allowed IS TRUE THEN fee_pct END`로 마스킹해 버리면(`Researcher_3` 1라운드 초안), 거래 가능 목록 문서가 없어 `tradability_status = 'UNKNOWN_OUT_OF_SCOPE'`인 **한국(`KR`)의 문서 A 직접 명시 수수료 `3.2%`까지 `NULL`로 증발**해 버린다!
   3개 에이전트(R2·R3·R5)가 PGlite 및 PostgreSQL 16.2 교차 실험 끝에 합의한 정답은 다음과 같다.
   - **운용 기본 표면(`v_effective_country_trading_policy` 및 `fn_answer_trade_query`)**에서는 원시 상속 수수료 컬럼을 아예 제거하고 오직 **`fee_pct_applicable`**만 노출하되, 마스킹 조건을 `WHEN tradability_status = 'NOT_TRADABLE' OR fee_status = 'CONFLICT_TIE' THEN NULL ELSE fee_pct`로 정의한다. 이로써 **스위스(`NOT_TRADABLE`)는 수수료와 거래시간이 모두 `NULL`로 완벽히 차단**되고, **한국(`UNKNOWN_OUT_OF_SCOPE`, `depth=0` 직접 사실)은 `3.2%`가 온전히 보존**되면서 상태 코드가 *"수수료는 3.2%이나 거래 가능 여부 문서는 미등록"*임을 정확히 알린다.
   - *"만약 스위스가 유럽 거래 가능 국가로 편입된다면 기본 수수료가 얼마일까?"*와 같은 가정(What-If) 질문은 기본 뷰가 아닌 별도 격리 함수 **`fn_whatif_fee()`**(`scenario = 'HYPOTHETICAL_NOT_APPLICABLE'` 라벨 강제)로만 라우팅하여 일반 질의에서의 누출 가능성을 원천 제거한다.

3. **실패 모드 C — 자정 경계 시간 연산 및 자유 SQL 환각:**
   `23:00-03:00` 구간에 표준 `BETWEEN`을 쓰면 항상 거짓이 되며, `<= 03:00` 폐구간을 쓰면 `03:00` 정각에 인접 세션과 충돌한다. 따라서 `CASE WHEN open < close THEN t >= open AND t < close ELSE t >= open OR t < close END`의 반개구간 `[open, close)` 불변 함수 `fn_is_open()`을 DB에 내장하고, 질의 라우팅은 **3계층 결정론 우선 라우터(3-Tier Deterministic-First Query Router)**로 운용한다. 단일 국가의 자격·수수료·시간 진단은 LLM이 파라미터 슬롯만 추출해 검증된 SQL 함수(`fn_answer_trade_query`)를 호출하고(Tier 1, SQL 문법/로직 오류 0%), 다국가 비교·집계·탐색 질의만 읽기 전용 시맨틱 뷰 위에서 제한된 Text-to-SQL + CHESS식 사후 단위 검증기를 실행하며(Tier 2) [20, 43], 시점 간 정책 변경 비교 같은 복합 질의는 단일 `REPEATABLE READ` 스냅샷 내 다단계 분해(Tier 3)로 처리한다 [21].

---

### 2.6 Finding 6: KMS 패러다임 비교(Vector RAG · GraphRAG · HippoRAG · StructRAG · TableRAG · Hybrid Dual-Store) 및 경제적 손익분기 분석

사용자의 *"문서들이라 해야 할지 RDB라 해야 할지 잘 엮어서 KMS를 만들고 싶다"*는 통찰을 최신 AI·데이터베이스 학계의 지형도 위에 위치시키기 위해, 2024~2026년 주류 지식 증강 패러다임들과 본 연구의 **Hybrid Dual-Store Ontology-RDB KMS**를 체계적으로 비교한다 [22, 23, 63, 64].

Microsoft Research의 **GraphRAG**(Edge et al., 2024)는 문서에서 LLM으로 엔티티 그래프를 추출하고 Leiden 커뮤니티 탐지와 계층적 커뮤니티 요약을 수행해 *"전체 문서군을 관통하는 핵심 주제는 무엇인가?"*와 같은 전역 요약(Query-Focused Summarization)에서 Vector RAG를 압도하지만, 적재 시 막대한 토큰 비용이 들고 요약 과정에서 정확한 수치(`5.4%`)·시간 경계(`23:00-03:00`)·부재 사실(`스위스 불가`)이 손실되며 적재 시점 ACID 충돌 차단이 불가능하다 [22]. 오하이오주립대의 **HippoRAG**(Gutiérrez et al., NeurIPS 2024)는 해마 색인 이론에 착안해 스키마리스 OpenIE 지식그래프 위에서 Personalized PageRank(PPR)를 실행함으로써 멀티홉 QA 정확도를 최대 20% 높이고 IRCoT 등 반복 검색 대비 속도를 6~13배, 비용을 10~30배 절감했으나, 스키마리스 구조상 기능적 속성 배타 제약이나 LCWA 완전성 판정을 보장할 수 없다 [63]. 중국과학원의 **StructRAG**(Li et al., ICLR 2025)는 질의 시점(Inference-time)에 라우터가 최적 표현 구조(표, 그래프, 트리 등)를 선택해 원문을 즉석 구조화한 뒤 추론함으로써 지식 집약적 멀티문서 추론 성능을 높였지만, **매 질의마다 동적 구조화를 반복하므로 응답 지연과 추론 비용이 크고 영속적인 기업 지식 원장(Single Source of Truth)이나 적재 시점 충돌 감사를 전혀 남기지 못한다** [23]. 반면 구글과 대만국립대의 **TableRAG**(Chen et al., NeurIPS 2024)는 백만 토큰 규모 테이블(Arcade, BIRD-SQL 확장)에서 질의 확장과 스키마·셀 단위 하이브리드 검색으로 컨텍스트 한계를 돌파하는 기법으로서, 본 아키텍처와 경쟁하는 대체재가 아니라 **KMS의 RDB 테이블·뷰가 수백 개로 늘어날 때 Text-to-SQL 앞단에서 관련 뷰와 도메인 셀 값을 정밀 검색해 주는 필수 보완 모듈**로 결합된다 [64].

| 평가 차원 | Vector RAG | GraphRAG [22] | HippoRAG [63] | StructRAG [23] | Pure KG (OWL/SPARQL) | **Hybrid Dual-Store Ontology-RDB KMS (본 설계)** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **질의 응답 지연시간** | 빠름 | 느림 (Map-Reduce) | 빠름 (단일 PPR) | 매우 느림 (질의 시 구조화) | 빠름~보통 | **매우 빠름** (인덱스 SQL 함수 수 ms + 경량 슬롯 추출) |
| **수치·시간 구간 연산 정밀도** | 낮음 | 낮음 | 보통 | 높음 | 보통 | **최상** (RDB `NUMERIC`, `[open,close)` 결정론 연산) |
| **LCWA 부정 추론 (`스위스` vs `일본`)** | 매우 낮음 | 낮음 | 낮음 | 보통 | 낮음 (기본 OWA) | **최상** (`coverage_statement` + 4치 인식론적 판정) |
| **적재 시점 지식 충돌 사전 차단** | 불가 | 불가 | 불가 | 불가 (영속 저장소 없음) | 부분 가능 (SHACL) | **최상** (6분류 Gatekeeper + `EXCLUDE` + 스팬 왕복 검증) |
| **비정형 단서·배경 맥락 보존** | 높음 | 보통 | 높음 | 높음 | 낮음 (트리플 외 소실) | **최상** (W3C PROV-O 원문 스팬 + `has_unmodeled_condition` 폴백) |
| **시점별 감사 추적성 (Auditability)** | 낮음 | 낮음 | 낮음 | 낮음 | 보통 | **최상** (SQL:2011 Bitemporal + 셀 단위 출처 계보) |

마지막으로 Devil's Advocate(`Researcher_5`)가 수행한 **경제적 손익분기 시뮬레이션(`econ.py`)**은 의사결정자가 반드시 알아야 할 냉정한 비용 진실을 제시한다. 1만 건의 문서(문서당 1.2만 토큰, 총 1.2억 입력 토큰)를 2-패스(추출 + 검증)로 적재할 때 초기 인제스천 비용을 정규화 단위 `360u`(입력 100만 토큰 비용 = `1u`)라 하자. 질의 시점에도 자연어를 슬롯이나 SQL로 변환하기 위해 경량 LLM 호출이 필요하므로, 순수 토큰 단가 차이(`RAG 0.0097u` vs `KMS SQL 경로 0.0075u`, 질의당 절감액 $\Delta c = 0.0022u$)만 놓고 오답 손실 비용을 0으로 가정하면 연간 손익분기 질의량 $Q^* = C_{\text{ing}}(1+\rho)/\Delta c$는 재추출이 없을 때($\rho=0$) **연 164,009건**, 연간 코퍼스 100% 재추출 시($\rho=1$) **연 328,018건**에 달한다. 그러나 수수료 오안내, 거래 불가 국가 오승인, 상충 약관 방치로 인한 **오답의 기대 손실 감소분($\Delta e \cdot L$)**을 반영하면 손익분기는 급격히 낮아진다. 질의당 기대 손실 감소가 `0.01u`일 때 손익분기는 **연 29,520건($\rho=0$)~59,041건($\rho=1$)**으로, 고위험 금융·법무 도메인(`0.1u`)에서는 **연 3,523건~7,045건**으로 떨어진다. 즉, **Ontology-RDB KMS는 "토큰 비용을 아끼기 위한 저렴한 RAG 대체재"가 아니라, "오답과 지식 충돌의 비용이 비싼 도메인에서 결정론적 정확성과 감사 가능성을 확보하기 위한 엔터프라이즈 인프라"**로 포지셔닝해야 한다.


---

## 3. Synthesis & Insights: End-to-End 통합 블루프린트 및 실행 검증

6개 연구 트랙의 조사 결과와 2라운드 교차 토론 합의를 통합하면, 사용자가 제시한 문서 A·B·C 시나리오로부터 엔터프라이즈 규모까지 확장 가능한 **3-평면(Ingestion Plane · Hybrid Dual-Store Plane · Deterministic-First Query Plane) 레퍼런스 아키텍처**가 완성된다.

### 3.1 3-평면 통합 시스템 아키텍처

1. **적재 평면 (Ingestion Plane — 비동기 신경-기호 파이프라인):**
   문서가 유입되면 ① 문단·표·각주 단위로 분할하여 바이트/문자 오프셋(`span_start`, `span_end`)을 고정하고 [9], ② 구조적 반복성이 높은 대량 양식 문서는 `EVAPORATE-Code+` 합성 파서로 [11], 자유 산문 규정은 `DocETL`의 자기 비평(`gleaning`) 및 문법 제약 디코딩(Outlines / Pydantic)으로 TBox 스키마에 맞춘 후보 클레임을 추출한다 [7, 12, 66]. 이어 ③ `EDC`(Extract-Define-Canonicalize)와 `scope_alias` 사전이 `"유럽 내"`, `"유럽"`, `"유럽 국가"`를 단일 정규 식별자 `EU`로 통합하며 미매칭 별칭은 추측 연결 없이 `UNRESOLVED` 큐로 보낸다 [44, 45, 46]. ④ **Symbolic Gatekeeper**가 원문 스팬 왕복 함의 검증(오링크 차단), `pySHACL` 형태·완전성 가드 검사 [8], `SAVEPOINT` 동률 드라이런(`fn_policy_ties`), 그리고 6분류 충돌/지지 라우팅(`NEW`, `IDEMPOTENT_REPLAY`, `CORROBORATION`, `SPECIFICITY_OVERRIDE`, `SUPERSEDE`, `CONFLICT`)을 수행한 뒤 원자적 트랜잭션으로 커밋한다 [62, 75]. 마지막으로 ⑤ 골든 역량 질문(Golden CQ) 회귀 테스트를 모두 통과했을 때만 블루-그린 방식으로 시맨틱 뷰와 카탈로그를 교체한다 [2, 36].

2. **저장·온톨로지 평면 (Storage & Ontology Plane — Hybrid Dual-Store):**
   도메인 개념과 계층 공리(`MarketScope`, `Region ⊥ Country`, `kms:partOf` 이행성)는 OWL 2 RL TBox로 관리하고 [65], 물리 데이터는 PostgreSQL의 **공통 거버넌스 헤더 + 강타입 도메인 서브타입 + `scope_closure` 폐포 테이블 + `coverage_statement`(LCWA 완전성 진술) + `policy_fee_modifier`(희귀 과금 예외) + `claim_condition`(비정형 잔여 단서)**에 저장한다 [48, 68, 71]. 모든 사실 행은 `claim_provenance`를 통해 원본 문서 스팬 저장소와 1:N(`PRIMARY` 및 `CORROBORATION`)으로 연결된다 [9, 75].

3. **질의 평면 (Query Plane — 3-Tier Deterministic-First Router):**
   외부 LLM이나 애플리케이션에는 원시 정규화 테이블을 숨기고 오직 검증된 시맨틱 계약 표면만 노출한다 [43, 54]. 단일 국가 자격·수수료·거래시간 진단은 파라미터화 SQL 함수(`fn_answer_trade_query`)가 결정론적으로 처리하고(Tier 1), 다국가 목록·비교·집계는 TableRAG식 스키마·셀 검색 [64]으로 축소된 읽기 전용 시맨틱 뷰(`v_effective_country_trading_policy`) 위에서 제한된 Text-to-SQL 및 CHESS식 단위 검증기로 실행하며(Tier 2) [20], 가정 시나리오는 `fn_whatif_fee`로, `has_unmodeled_condition = TRUE`가 켜진 행은 연결된 원문 스팬 인용으로 자동 보강하여 최종 자연어 답변을 합성한다. 외부 RDF/SPARQL 시스템 연동이 필요한 경우 동일 RDB 뷰 위에 W3C R2RML/Direct Mapping과 **Ontop** 가상 지식그래프를 얹어 무복제로 서비스한다 [15, 16, 49, 50, 57].

### 3.2 핵심 통합 PostgreSQL 명세 및 47/47 실행 검증 요약

본 연구팀(`Researcher_5` PostgreSQL 16.2 PoC v2 47/47 통과 및 `Researcher_3` PGlite 45/45 통과)이 실제 데이터베이스 엔진 위에서 검증을 마친 핵심 시맨틱 함수 및 게이트키퍼 계약 구조는 다음과 같다.

```sql
-- 1. SQL:2011 반개구간 [open, close) 자정 경계 판정 함수
CREATE OR REPLACE FUNCTION fn_is_open(o time, c time, t time)
RETURNS boolean LANGUAGE sql IMMUTABLE STRICT AS $$
  SELECT CASE WHEN o < c THEN (t >= o AND t < c)
              ELSE            (t >= o OR  t < c) END;
$$;

-- 2. 단일 국가 정책 진단 시맨틱 계약 함수 (Tier-1 Deterministic Route)
--    * 투영-술어 분리로 부분 제약 위반 시에도 수수료 보존 (0-row 방지)
--    * LCWA 인간 승인 가드(completeness_approved_by)로 스위스(NOT_TRADABLE) vs 한국/일본(UNKNOWN) 분리
--    * NOT_TRADABLE 및 CONFLICT_TIE 시에만 수수료·거래시간 대칭 마스킹 (한국 3.2% 보존 + 스위스 5.4% 누출 차단)
SELECT * FROM fn_answer_trade_query('프랑스', TIME '22:00', DATE '2026-12-18');
```

| 검증 시나리오 및 투입 문서 | `answer_status` | `tradability_status` | `fee_pct_applicable` | `is_open` | `has_unmodeled_condition` | 최종 KMS 응답 판정 요약 (PostgreSQL 16.2 실측) |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Q1. `"저 스위스 거래하고 싶은데요?"`** (Doc A·B·C) | `OK` | **`NOT_TRADABLE`** | **`NULL`** (누출 차단) | **`NULL`** | `FALSE` | 유럽 허용 목록(Doc C: 프랑스·독일·영국, 완전성 승인됨) 제외로 거래 불가 |
| **Q1-WhatIf. `"스위스가 편입되면 수수료?"`** (`fn_whatif_fee`) | `HYPOTHETICAL` | — | `5.40` (가정치) | — | — | 기본 뷰와 분리된 가정 경로에서만 유럽 기준 `5.4%` 시뮬레이션 반환 |
| **Q2. `"프랑스 22시 거래 수수료 얼마임?"`** (Doc A·B·C) | `OK` | **`TRADABLE`** | **`5.40`** (EU 상속) | **`FALSE`** | `FALSE` | 수수료는 `5.4%`이나 거래시간(`23:00~03:00 KST`) 외 시각이라 `22:00` 주문 불가 |
| **Q3. `"영국 새벽 1시 거래 수수료?"`** (+Doc D: 영국 4.2%) | `OK` | **`TRADABLE`** | **`4.20`** (GB 오버라이드) | **`TRUE`** | `FALSE` | 영국 특례 `4.2%`가 유럽 `5.4%`를 오버라이드하며 자정 넘김 `01:00` 거래 가능 |
| **Q4. `"한국 주식거래 수수료 및 가능 여부?"`** (Doc A·B·C) | `OK` | **`UNKNOWN_OUT_OF_SCOPE`** | **`3.20`** (직접 사실 보존) | **`NULL`** | `FALSE` | 수수료는 `3.2%`(Doc A)로 확인되나 한국 거래 가능 여부 및 시간 문서는 미등록 |
| **Q5. `"일본 주식거래 가능해?"`** (아시아 문서 미적재) | `OK` | **`UNKNOWN_OUT_OF_SCOPE`** | `NULL` | `NULL` | `FALSE` | 아시아·일본 권역 정책 문서 미수집 상태 (`거래 불가` 오판 방지) |
| **Doc E 유입** (*"유럽 수수료 4.9%"*, 개정 표시 없음) | `CONFLICT` 격리 | 기존 `5.40%` 유지 | — | — | — | `fn_ingest_fee_claim` 및 `EXCLUDE` 제약이 포착해 `conflict_queue` 이송 |
| **Doc A2/A3 유입** (*"유럽 5.4%"* 타 문서 / 미러 사본) | `CORROBORATION` | `fee_independent_sources = 2` | `5.40` | — | — | 충돌 오류 없이 출처만 누적하며 `origin_group`으로 미러 사본 중복 카운트 방지 |
| **Doc F 유입** (*"프랑스... 단, 공휴일 제외"*) | `OK` | `TRADABLE` | `5.40` | — | **`TRUE`** (`[F:23-32]`) | 정형 값과 함께 원문 단서 스팬(`단, 공휴일 제외`)을 자동 동반 인용 |
| **다중 부모 동률** (`EU 5.4%` vs `솅겐 3.0%`, 우위 미선언) | `TIE_BLOCKED` / `AMBIGUOUS_POLICY` | — | **`NULL`** | — | — | 적재 드라이런에서 롤백 차단; 강제 존재 시에도 임의 `LIMIT 1` 대신 동률 경고 |

---

## 4. Limitations & Caveats (한계점 및 주의사항)

본 연구의 엄격한 학술·공학적 정직성 기준에 따라, 아키텍처 도입 시 반드시 유념해야 할 여섯 가지 한계와 경계 조건을 명시한다.

1. **어휘 기반 스팬 왕복 검증의 대명사·표 한계:** PoC v2의 `gatekeeper.py`에 구현된 스팬 왕복 검증(수치 리터럴 일치 + 최근접 엔티티 별칭 매칭 + `'한국시간'` 접미사 가드)은 문서 D를 독일로 잘못 연결한 오링크를 정확히 차단했으나, *"동 시장의 경우 수수료는 4.0%임"*처럼 지칭어(coreference)나 다단 표 헤더에 의존하는 문장은 `FAIL_NO_ENTITY`로 보수적 격리(False Rejection)한다. 실전 PDF 약관에서는 문맥이 보강된 경량 자연어 함의(NLI) 모델이나 LLM 교차 검증기로 교체하고 정밀도·재현율을 실측해야 한다.
2. **완전성 단서(`is_exhaustive`) 추출의 본질적 모호성:** 문서 C의 `"프랑스, 독일, 영국 입니다"`를 완전 열거로 볼지 예시로 볼지는 한국어 화용론적 맥락에 의존한다. 기계 추출기가 단독으로 폐쇄 세계 부정을 발동하면 위험하므로, 완전성 진술(`coverage_statement`)의 최종 활성화는 반드시 정책 담당자의 승인(`completeness_approved_by`)을 거치도록 운영 프로세스를 설계해야 한다.
3. **외재적 벤치마크 수치의 도메인 전이 주의:** 본문에서 인용한 Sequeda 등(`16.7% → 54.2%`) [38] 및 Allemang & Sequeda(`72.55%`) [39]의 정확도 향상 폭은 43개 문항의 단일 보험 엔터프라이즈 스키마에서 측정된 것이며, Qing Ye(`37.0% → 77.4%`) [54]와 Zhang 등(`+4.2%p`) [43]은 2026년 공개 프리프린트로서 특정 벤치마크 분할(DABStep, BIRD-Union)에 종속된다. 따라서 해당 수치를 자사 KMS의 보장 정확도로 직접 외삽해서는 안 되며, 자사 문서 기반 골든 CQ 벤치마크에서 별도 A/B 측정을 수행해야 한다.
4. **목록형 정책의 개정 단위:** 수수료율 같은 스칼라 사실은 단일 행의 `daterange` 마감으로 개정이 끝나지만, `"스위스도 거래 가능 국가에 추가"`와 같은 허용 목록 변경은 멤버 행 1건 추가가 아니라 해당 권역의 완전성 스냅샷 버전(`policy_version_id`) 전체의 승계(Supersede)로 처리해야 시점별 LCWA 무결성이 깨지지 않는다.
5. **타임존 및 일광절약시간(DST):** 문서 B는 *"한국시간 기준"*으로 고정되어 `TIME` 연산이 안전하지만, *"런던 현지시간 08:00-16:30"*처럼 서머타임이 적용되는 현지 거래소 기준 문서는 고정 KST 오프셋으로 환산 저장하면 연 2회 1시간 오차가 발생한다. 이 경우 IANA 타임존(`Europe/London`)과 거래소 휴장일 캘린더를 결합해 질의 시점의 `TIMESTAMPTZ` 세션 구간으로 동적 확장해야 한다.
6. **TBox 대규모 변경 시 재추출 비용:** 경제성 분석(§2.6)에서 확인했듯 코어 온톨로지(TBox)가 빈번히 흔들려 전체 코퍼스를 재추출($\rho \ge 1$)하면 손익분기점이 급격히 악화된다. 따라서 초기 구축 단계에서 대표 문서 표본과 핵심 CQ 세트로 TBox를 충분히 안정화한 뒤 대량 적재에 들어가야 한다.

---

## 5. Recommendations: 단계별 실행 로드맵, 기술 스택 및 품질 루브릭

### 5.1 4단계 점진적 구축 로드맵

- **Phase 1 — 역량 질문(CQ) 확정 및 코어 TBox·SHACL 설계 (2~3주):** 대표 정책 문서 50~100건과 실제 고객/실무자 빈출 질문에서 긍정·부정·시간경계·예외오버라이드를 포함한 **골든 CQ 50문항**을 추출한다(OntoChat 방식 활용) [2, 30]. OntoClean 메타속성 점검(`+R` 개체 vs `~R +D` 정책 역할 분리, `partOf` vs `subClassOf` 분리) [1]과 OOPS! 스캔(**Critical 결함 0건**) [4, 28, 29]을 통과한 코어 OWL 2 TBox 및 SHACL 제약을 확정한다 [8].
- **Phase 2 — PostgreSQL Hybrid Dual-Store 및 6분류 Gatekeeper 구축 (3~4주):** PostgreSQL 16+(`btree_gist` 활성화) 위에 `policy_assertion` 슈퍼타입 + 강타입 도메인 서브타입 + `scope_closure` + `coverage_statement`(LCWA) + `claim_provenance`(W3C PROV-O) 스키마를 배포한다 [9, 62, 71]. 반정형 양식 문서는 `EVAPORATE-Code+` 파서로 [11], 비정형 산문은 `DocETL` + 문법 제약 추출기 [12, 66]로 연결하고, 스팬 왕복 검증 및 6분류 충돌/지지 라우터를 가동한다.
- **Phase 3 — 시맨틱 계약 뷰 및 3-Tier Text-to-SQL 라우터 연동 (2~3주):** 원시 테이블 접근을 차단하고 `v_effective_country_trading_policy`, `fn_answer_trade_query`(Tier 1 진단), `fn_whatif_fee`(가정 격리)를 배포한다 [43, 54]. 대규모 테이블 확장 시 TableRAG식 스키마·셀 검색기 [64]와 CHESS식 사후 단위 검증기 [20], 그리고 `has_unmodeled_condition` 원문 스팬 인용 합성기를 결합한다.
- **Phase 4 — 경제성 기반 스키마 진화(DataGuide + PRISM SMO) 운영화 (지속):** 신규 속성은 `policy_fee_modifier` 및 `policy_extension_registry`로 무중단 수집하고 [48], 기대 오답 손실 감소 가치($V_k \ge 2 M_k$)를 충족하는 속성만 PRISM SMO 절차로 정식 컬럼·뷰에 추가(Additive Evolution)한다 [51, 52, 53].

### 5.2 감사 완료 오픈소스 기술 스택 권고 (`Jr_Researcher` 라이선스·보관 상태 검증 반영)

| 파이프라인 계층 | 권장 도구 | 라이선스 / 언어 | 채택 등급 및 실무 주의사항 |
| :--- | :--- | :--- | :--- |
| **온톨로지 설계 및 정적 검증** | **Protégé** + **OOPS!** + **pySHACL** | BSD-2 / Web / Apache-2.0 (Java, Python) | **표준 채택.** TBox 편집, 33개 자동 결함 스캔 [28, 29], 적재 전 SHACL 제약 검증 [8] (`Owlready2`는 LGPL-3.0 및 내장 추론기 라이선스 별도 검토 필요) |
| **문서 구조화 추출 및 정규화** | **DocETL** + **Outlines** (+ 반정형 **EVAPORATE**) | MIT / Apache-2.0 (Python) | **핵심 채택.** 복합 조건 `gleaning`/`resolve` 재작성 [12], 정규식/CFG 문법 제약 디코딩 [66], 대량 양식 파이썬 추출기 합성 [11] (`OntoGPT`/SPIRES [7] 및 `Palimpzest` [14]는 파일럿 비교용) |
| **정형·출처 이중 저장소** | **PostgreSQL 16+** (`btree_gist`, `pgvector`) | PostgreSQL License (C / SQL) | **운영 기반.** SQL:2011 범위 배타 제약(`EXCLUDE USING gist`), Closure 조인, PROV-O 스팬 및 폴백 벡터 검색 통합 [9, 62] |
| **시맨틱 레이어 및 Text-to-SQL** | **PostgreSQL Semantic Views/Functions** + **WrenAI** 또는 **Cube** | Apache-2.0 (Python, Rust/TS) | **권장 후보.** 시맨틱 계약(MDL) 기반 자연어 질의 및 지표 거버넌스 (**주의:** `Vanna`는 2026-03-29부로 GitHub 저장소가 보관(archived) 처리되었으므로 신규 채택 보류 권고) |
| **가상 지식그래프 (선택적)** | **Ontop** | Apache-2.0 (Java) | **선택 채택.** 사내에 SPARQL/RDF 온톨로지 소비자가 존재할 때 R2RML 매핑으로 동일 PostgreSQL 뷰를 가상 노출 [15, 16, 57] |

### 5.3 "좋은 온톨로지 · 좋은 RDB KMS" 정량 Go/No-Go 배포 게이트

프로덕션 배포 및 스키마 버전 업그레이드 시 다음 6개 정량 기준을 CI/CD 게이트로 강제할 것을 권고한다.
1. **OntoClean & OOPS! 무결성:** OntoClean 강직성 역전(`+R ⊑ ~R`) **0건** [1], OOPS! Critical 결함 **0건** [4, 28].
2. **골든 긍정·부정 CQ 통과율:** 핵심 긍정 CQ 통과율 **100%**, LCWA 부정 및 미수집 분리 CQ(`스위스=NOT_TRADABLE` vs `일본/한국=UNKNOWN_OUT_OF_SCOPE`) 통과율 **100%** [2, 71].
3. **부분 제약 위반 정보 보존율:** `"프랑스 22시 수수료"` 유형 테스트셋에서 `0-row` 공집합 붕괴율 **0%** 및 유효 속성(수수료 `5.4%`) 보존율 **100%** [17, 54].
4. **비허용 국가 속성 누출률:** `NOT_TRADABLE` 판정 국가에 대해 기본 질의 표면에서 상속 수수료나 거래시간이 숫자로 노출되는 비율 **0%**.
5. **충돌 및 오링크 방어율:** 합성 모순 문서(`Doc E`) 및 다중 부모 동률 주입 시 DB/Gatekeeper 차단율 **100%**, 스팬 왕복 검증 후 잔존 엔티티 오링크율 **< 0.5%** [25, 58].
6. **셀 단위 출처 역추적률:** 반환되는 모든 수치·자격·단서 응답이 유효한 `(doc_id, span_start, span_end)` 원문 근거와 1:1 매칭되는 비율 **100%** [9].


---

## 6. Bibliography (검증 완료 정본 참고문헌)

아래 75건의 참고문헌은 모두 `Jr_Researcher`(`t4j`)의 전수 서지·수치 팩트체크 감사를 통과하여 `sources.jsonl` 및 `evidence.jsonl`에 등록된 정본 문헌이다(저자 철회가 확인된 프리프린트 `arXiv:2504.07640` 등은 감사 단계에서 영구 배제됨).

[1] (SRC-01) Nicola Guarino, Christopher A. Welty (2002). *Evaluating ontological decisions with OntoClean*. **CACM 45(2)**. URL: https://dblp.org/rec/journals/cacm/GuarinoW02.html
[2] (SRC-02) Michael Grüninger, Mark S. Fox (1995). *Methodology for the Design and Evaluation of Ontologies*. **IJCAI Workshop on Basic Ontological Issues in Knowledge Sharing**. URL: https://eil.mie.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf
[3] (SRC-03) Astrid Duque-Ramos, Jesualdo Tomás Fernández-Breis, Robert Stevens, Nathalie Aussenac-Gilles (2011). *OQuaRE: A SQuaRE-based Approach for Evaluating the Quality of Ontologies*. **Journal of Research and Practice in Information Technology 43(2)**. URL: https://research.manchester.ac.uk/en/publications/oquare-a-square-based-approach-for-evaluating-the-quality-of-onto/
[4] (SRC-04) María Poveda-Villalón, Asunción Gómez-Pérez, Mari Carmen Suárez-Figueroa (2014). *OOPS! (OntOlogy Pitfall Scanner!): An On-line Tool for Ontology Evaluation*. **IJSWIS 10(2)**. URL: https://ideas.repec.org/a/igg/jswis0/v10y2014i2p7-34.html
[5] (SRC-05) Samir Tartir, I. Budak Arpinar, Michael Moore, Amit P. Sheth, Boanerges Aleman-Meza (2005). *OntoQA: Metric-Based Ontology Quality Analysis*. **IEEE ICDM Workshop on Knowledge Acquisition from Distributed, Autonomous, Semantically Heterogeneous Data and Knowledge Sources**. URL: https://corescholar.libraries.wright.edu/knoesis/660/
[6] (SRC-06) Hamed Babaei Giglou, Jennifer D'Souza, Sören Auer (2023). *LLMs4OL: Large Language Models for Ontology Learning*. **ISWC**. URL: https://arxiv.org/abs/2307.16648
[7] (SRC-07) J Harry Caufield, Harshad Hegde, Vincent Emonet, Nomi L Harris, Marcin P Joachimiak, Nicolas Matentzoglu, HyeongSik Kim, Sierra Moxon, Justin T Reese, Melissa A Haendel, Peter N Robinson, Christopher J Mungall (2024). *Structured Prompt Interrogation and Recursive Extraction of Semantics (SPIRES): a method for populating knowledge bases using zero-shot learning*. **Bioinformatics 40(3)**. URL: https://pubmed.ncbi.nlm.nih.gov/38383067/
[8] (SRC-08) W3C RDF Data Shapes Working Group (2017). *Shapes Constraint Language (SHACL)*. **W3C Recommendation**. URL: https://www.w3.org/TR/2017/REC-shacl-20170720/
[9] (SRC-09) Timothy Lebo, Satya Sahoo, Deborah McGuinness (eds.) (2013). *PROV-O: The PROV Ontology*. **W3C Recommendation**. URL: https://www.w3.org/TR/2013/REC-prov-o-20130430/
[10] (SRC-10) Xueqing Wu, Jiacheng Zhang, Hang Li (2022). *Text-to-Table: A New Way of Information Extraction*. **ACL (Long Papers)**. URL: https://aclanthology.org/2022.acl-long.180/
[11] (SRC-11) Simran Arora, Brandon Yang, Sabri Eyuboglu, Avanika Narayan, Andrew Hojel, Immanuel Trummer, Christopher Ré (2023). *Language Models Enable Simple Systems for Generating Structured Views of Heterogeneous Data Lakes*. **PVLDB 17(2)**. URL: https://www.vldb.org/pvldb/vol17/p92-arora.pdf
[12] (SRC-12) Shreya Shankar, Tristan Chambers, Tarak Shah, Aditya G. Parameswaran, Eugene Wu (2025). *DocETL: Agentic Query Rewriting and Evaluation for Complex Document Processing*. **PVLDB 18(9)**. URL: https://www.vldb.org/pvldb/vol18/p3035-shankar.pdf
[13] (SRC-13) Liana Patel, Siddharth Jha, Melissa Pan, Harshit Gupta, Parth Asawa, Carlos Guestrin, Matei Zaharia (2025). *Semantic Operators and Their Optimization: Enabling LLM-Based Data Processing with Accuracy Guarantees in LOTUS*. **PVLDB 18**. URL: https://www.vldb.org/pvldb/vol18/p4171-patel.pdf
[14] (SRC-14) Chunwei Liu, Matthew Russo, Michael Cafarella, Lei Cao, Peter Baile Chen, Zui Chen, Michael Franklin, Tim Kraska, Samuel Madden, Rana Shahout, Gerardo Vitagliano (2025). *Palimpzest: Optimizing AI-Powered Analytics with Declarative Query Processing*. **CIDR**. URL: https://vldb.org/cidrdb/2025/palimpzest-optimizing-ai-powered-analytics-with-declarative-query-processing.html
[15] (SRC-15) Souripriya Das, Seema Sundara, Richard Cyganiak (eds.) (2012). *R2RML: RDB to RDF Mapping Language*. **W3C Recommendation**. URL: https://www.w3.org/TR/r2rml/
[16] (SRC-16) Diego Calvanese, Benjamin Cogrel, Sarah Komla-Ebri, Roman Kontchakov, Davide Lanti, Martin Rezk, Mariano Rodriguez-Muro, Guohui Xiao (2017). *Ontop: Answering SPARQL Queries over Relational Databases*. **Semantic Web 8(3)**. URL: https://www.inf.unibz.it/~calvanese/papers-html/SWJ-2017.html
[17] (SRC-17) Jinyang Li, Binyuan Hui, Ge Qu, Jiaxi Yang, Binhua Li, Bowen Li, Bailin Wang, Bowen Qin, Ruiying Geng, Nan Huo, Xuanhe Zhou, Chenhao Ma, Guoliang Li, Kevin Chang, Fei Huang, Reynold Cheng, Yongbin Li (2023). *Can LLM Already Serve as A Database Interface? A BIg Bench for Large-Scale Database Grounded Text-to-SQLs*. **NeurIPS Datasets and Benchmarks**. URL: https://proceedings.neurips.cc/paper_files/paper/2023/hash/83fc8fab1710363050bbd1d4b8cc0021-Abstract-Datasets_and_Benchmarks.html
[18] (SRC-18) Fangyu Lei, Jixuan Chen, Yuxiao Ye, Ruisheng Cao, Dongchan Shin, Hongjin Su, Zhaoqing Suo, Hongcheng Gao, Wenjing Hu, Pengcheng Yin, Victor Zhong, Caiming Xiong, Ruoxi Sun, Qian Liu, Sida Wang, Tao Yu (2025). *Spider 2.0: Evaluating Language Models on Real-World Enterprise Text-to-SQL Workflows*. **ICLR**. URL: https://arxiv.org/abs/2411.07763
[19] (SRC-19) Mohammadreza Pourreza, Davood Rafiei (2023). *DIN-SQL: Decomposed In-Context Learning of Text-to-SQL with Self-Correction*. **NeurIPS**. URL: https://proceedings.neurips.cc/paper_files/paper/2023/hash/72223cc66f63ca1aa59edaec1b3670e6-Abstract-Conference.html
[20] (SRC-20) Shayan Talaei, Mohammadreza Pourreza, Yu-Chen Chang, Azalia Mirhoseini, Amin Saberi (2024). *CHESS: Contextual Harnessing for Efficient SQL Synthesis*. **arXiv 2405.16755**. URL: https://arxiv.org/abs/2405.16755
[21] (SRC-21) Mohammadreza Pourreza, Hailong Li, Ruoxi Sun, Yeounoh Chung, Shayan Talaei, Gaurav Tarlok Kakkar, Yu Gan, Amin Saberi, Fatma Ozcan, Sercan O. Arik (2025). *CHASE-SQL: Multi-Path Reasoning and Preference Optimized Candidate Selection in Text-to-SQL*. **ICLR**. URL: https://arxiv.org/abs/2410.01943
[22] (SRC-22) Darren Edge, Ha Trinh, Newman Cheng, Joshua Bradley, Alex Chao, Apurva Mody, Steven Truitt, Jonathan Larson (2024). *From Local to Global: A Graph RAG Approach to Query-Focused Summarization*. **arXiv 2404.16130**. URL: https://arxiv.org/abs/2404.16130
[23] (SRC-23) Zhuoqun Li, Xuanang Chen, Haiyang Yu, Hongyu Lin, Yaojie Lu, Qiaoyu Tang, Fei Huang, Xianpei Han, Le Sun, Yongbin Li (2025). *StructRAG: Boosting Knowledge Intensive Reasoning of LLMs via Inference-time Hybrid Information Structurization*. **ICLR**. URL: https://arxiv.org/abs/2410.08815
[24] (SRC-24) Rongwu Xu, Zehan Qi, Zhijiang Guo, Cunxiang Wang, Hongru Wang, Yue Zhang, Wei Xu (2024). *Knowledge Conflicts for LLMs: A Survey*. **EMNLP**. URL: https://aclanthology.org/2024.emnlp-main.486/
[25] (SRC-25) Theodoros Rekatsinas, Xu Chu, Ihab F. Ilyas, Christopher Ré (2017). *HoloClean: Holistic Data Repairs with Probabilistic Inference*. **PVLDB 10(11)**. URL: https://dblp.org/rec/journals/pvldb/RekatsinasCIR17.html
[26] (SRC-26) Hamed Babaei Giglou, Jennifer D'Souza, Sören Auer (2024). *LLMs4OL 2024 Overview: The 1st Large Language Models for Ontology Learning Challenge*. **arXiv**. URL: https://arxiv.org/abs/2409.10146
[27] (SRC-27) Hamed Babaei Giglou, Jennifer D’Souza, Nandana Mihindukulasooriya, Sören Auer (2025). *LLMs4OL 2025 Overview: The 2nd Large Language Models for Ontology Learning Challenge*. **Open Conference Proceedings 6**. URL: https://www.tib-op.org/ojs/index.php/ocp/article/download/2913/2922
[28] (SRC-28) OOPS! (2026). *Pitfall Catalogue*. **OOPS! website (조회연도)**. URL: https://oops.linkeddata.es/catalogue.jsp
[29] (SRC-29) OOPS! (2026). *OOPS! About Us*. **OOPS! website (조회연도)**. URL: https://oops.linkeddata.es/aboutus.jsp
[30] (SRC-30) Bohui Zhang, Valentina Anita Carriero, Katrin Schreiberhuber, Stefani Tsaneva, Lucía Sánchez González, Jongmo Kim, Jacopo de Berardinis (2024). *OntoChat: a Framework for Conversational Ontology Engineering using Language Models*. **ESWC special track**. URL: https://arxiv.org/abs/2403.05921
[31] (SRC-31) Anna Sofia Lippolis, Mohammad Javad Saeedizade, Robin Keskisärkkä, Sara Zuppiroli, Miguel Ceriani, Aldo Gangemi, Eva Blomqvist, Andrea Giovanni Nuzzolese (2025). *Ontology Generation using Large Language Models*. **arXiv**. URL: https://arxiv.org/abs/2503.05388
[32] (SRC-32) Jiaxin Bai, Wei Fan, Qi Hu, Qing Zong, Chunyang Li, Hong Ting Tsang, Hongyu Luo, Yauwai Yim, Haoyu Huang, Xiao Zhou, Feng Qin, Tianshi Zheng, Xi Peng, Xin Yao, Huiwen Yang, Leijie Wu, JI Yi, Gong Zhang, Renhai Chen, Yangqiu Song (2026). *AutoSchemaKG: Autonomous Knowledge Graph Construction through Dynamic Schema Induction from Web-Scale Corpora*. **ACL Long Papers**. URL: https://aclanthology.org/2026.acl-long.942/
[33] (SRC-33) Andrew Burton-Jones, Veda C. Storey, Vijayan Sugumaran, Punit Ahluwalia (2005). *A semiotic metrics suite for assessing the quality of ontologies*. **Data & Knowledge Engineering**. URL: https://doi.org/10.1016/j.datak.2004.11.010
[34] (SRC-34) Jiao Tao, Evren Sirin, Jie Bao, Deborah L. McGuinness (2010). *Integrity Constraints in OWL*. **AAAI**. URL: https://cdn.aaai.org/ojs/7525/7525-13-11055-1-2-20201228.pdf
[35] (SRC-35) Efstratios Skaperdas, Kristi Cami, Nick Bassiliades (2026). *OG-NSD: Neuro-Symbolic Ontology Drafting from Natural-Language Requirements*. **CEUR Workshop Proceedings 4246**. URL: https://ceur-ws.org/Vol-4246/llms4kgoe-6.pdf
[36] (SRC-36) Anna Sofia Lippolis, Mohammad Javad Saeedizade, Robin Keskisärkkä, Aldo Gangemi, Eva Blomqvist, Andrea Giovanni Nuzzolese (2025). *Large Language Models Assisting Ontology Evaluation*. **arXiv**. URL: https://arxiv.org/abs/2507.14552
[37] (SRC-37) Jiayi Li, Ziyuan Wang, Daniel Garijo, María Poveda-Villalón (2026). *CQ4OE: A benchmark for assessing LLM-assisted ontology generation from competency questions*. **arXiv**. URL: https://arxiv.org/abs/2609.26029
[38] (SRC-38) Juan F. Sequeda, Dean Allemang, Bryon Jacob (2024). *A Benchmark to Understand the Role of Knowledge Graphs on Large Language Model's Accuracy for Question Answering on Enterprise SQL Databases*. **GRADES-NDA (arXiv 2023)**. URL: https://arxiv.org/abs/2311.07509
[39] (SRC-39) Dean Allemang, Juan Sequeda (2024). *Increasing the LLM Accuracy for Question Answering: Ontologies to the Rescue!*. **arXiv**. URL: https://arxiv.org/abs/2405.11706
[40] (SRC-40) Yizhu Jiao, Ming Zhong, Sha Li, Ruining Zhao, Siru Ouyang, Heng Ji, Jiawei Han (2023). *Instruct and Extract: Instruction Tuning for On-Demand Information Extraction*. **EMNLP**. URL: https://arxiv.org/abs/2310.16040
[41] (SRC-41) Michał Pietruszka, Michał Turski, Łukasz Borchmann, Tomasz Dwojak, Gabriela Nowakowska, Karolina Szyndler, Dawid Jurkiewicz, Łukasz Garncarek (2024). *STable: Table Generation Framework for Encoder-Decoder Models*. **EACL**. URL: https://aclanthology.org/2024.eacl-long.151/
[42] (SRC-42) Qin Wang, Youhuan Li, Yansong Feng, Si Chen, Ziming Li, Pan Zhang, Zihui Si, Yixuan Chen, Zhichao Shi, Zebin Huang, Guo Chen, Wenqiang Jin (2025). *Text2Schema: Filling the Gap in Designing Database Table Structures based on Natural Language*. **arXiv**. URL: https://arxiv.org/abs/2503.23886
[43] (SRC-43) Shi Heng Zhang, Zhengjie Miao, Jiannan Wang (2026). *The Case for Text-to-SQL Friendly Logical Database Design*. **arXiv**. URL: https://arxiv.org/abs/2606.03145
[44] (SRC-44) Bowen Zhang, Harold Soh (2024). *Extract, Define, Canonicalize: An LLM-based Framework for Knowledge Graph Construction*. **EMNLP**. URL: https://aclanthology.org/2024.emnlp-main.548/
[45] (SRC-45) Avanika Narayan, Ines Chami, Laurel Orr, Christopher Ré (2022). *Can Foundation Models Wrangle Your Data?*. **PVLDB 16(4)**. URL: https://www.vldb.org/pvldb/vol16/p738-narayan.pdf
[46] (SRC-46) Ralph Peeters, Aaron Steiner, Christian Bizer (2025). *Entity Matching using Large Language Models*. **EDBT**. URL: https://arxiv.org/abs/2310.11244
[47] (SRC-47) P. M. Nadkarni, L. Marenco, R. Chen, E. Skoufos, G. Shepherd, P. Miller (1999). *Organization of Heterogeneous Scientific Data Using the EAV/CR Representation*. **JAMIA 6(6)**. URL: https://doi.org/10.1136/jamia.1999.0060478
[48] (SRC-48) Zhen Hua Liu, Beda Hammerschmidt, Doug McMahon, Ying Lu, Hui Joe Chang (2016). *Closing the functional and Performance Gap between SQL and NoSQL*. **SIGMOD**. URL: https://static.aminer.org/pdf/20170130/pdfs/sigmod/rynhggr92vaql4nwk7xobtthcue8dipf.pdf
[49] (SRC-49) Marcelo Arenas, Alexandre Bertails, Eric Prud’hommeaux, Juan Sequeda (eds.) (2012). *A Direct Mapping of Relational Data to RDF*. **W3C Recommendation**. URL: https://www.w3.org/TR/rdb-direct-mapping/
[50] (SRC-50) Guohui Xiao, Diego Calvanese, Roman Kontchakov, Domenico Lembo, Antonella Poggi, Riccardo Rosati, Michael Zakharyaschev (2018). *Ontology-Based Data Access: A Survey*. **IJCAI**. URL: https://doi.org/10.24963/ijcai.2018/777
[51] (SRC-51) Carlo Curino, Hyun Jin Moon, Carlo Zaniolo (2008). *Graceful database schema evolution: the PRISM workbench*. **PVLDB 1(1)**. URL: https://doi.org/10.14778/1453856.1453939
[52] (SRC-52) Carlo A. Curino, Hyun Jin Moon, Alin Deutsch, Carlo Zaniolo (2010). *Update Rewriting and Integrity Constraint Maintenance in a Schema Evolution Support System: PRISM++*. **PVLDB 4**. URL: https://www.vldb.org/pvldb/vol4/p117-curino.pdf
[53] (SRC-53) Carlo Curino, Hyun Jin Moon, Alin Deutsch, Carlo Zaniolo (2013). *Automating the database schema evolution process*. **The VLDB Journal 22**. URL: https://vldb.org/vldb_journal/index.php/component/article_manager/article/1251
[54] (SRC-54) Qing Ye (2026). *Which Part of the Context Layer Does the Work? Separating Semantic Content from Retrieval Scaffolding in Text-to-SQL Agents*. **arXiv v1**. URL: https://arxiv.org/html/2609.22259v1
[55] (SRC-55) Bing Wang, Changyu Ren, Jian Yang, Xinnian Liang, Jiaqi Bai, LinZheng Chai, Zhao Yan, Qian-Wen Zhang, Di Yin, Xing Sun, Zhoujun Li (2025). *MAC-SQL: A Multi-Agent Collaborative Framework for Text-to-SQL*. **COLING**. URL: https://aclanthology.org/2025.coling-main.36/
[56] (SRC-56) Dawei Gao, Haibin Wang, Yaliang Li, Xiuyu Sun, Yichen Qian, Bolin Ding, Jingren Zhou (2024). *Text-to-SQL Empowered by Large Language Models: A Benchmark Evaluation*. **PVLDB 17(5)**. URL: https://vldb.org/pvldb/vol17/p1132-gao.pdf
[57] (SRC-57) Guohui Xiao, Davide Lanti, Roman Kontchakov, Sarah Komla-Ebri, Elem Güzel-Kalaycı, Linfang Ding, Julien Corman, Benjamin Cogrel, Diego Calvanese, Elena Botoeva (2020). *The Virtual Knowledge Graph System Ontop*. **ISWC**. URL: https://www.inf.unibz.it/~calvanese/papers/xiao-etal-ISWC-2020.pdf
[58] (SRC-58) Zhaochen Su, Jun Zhang, Xiaoye Qu, Tong Zhu, Yanshu Li, Jiashuo Sun, Juntao Li, Min Zhang, Yu Cheng (2024). *ConflictBank: A Benchmark for Evaluating Knowledge Conflicts in Large Language Models*. **NeurIPS Datasets and Benchmarks**. URL: https://proceedings.neurips.cc/paper_files/paper/2024/file/baf4b960d118f838ad0b2c08247a9ebe-Paper-Datasets_and_Benchmarks_Track.pdf
[59] (SRC-59) Giovanni Casini, Umberto Straccia (2013). *Defeasible Inheritance-Based Description Logics*. **JAIR 48**. URL: https://researchspace.csir.co.za/server/api/core/bitstreams/895ed39c-a61d-48b7-97a5-b8860b2ca970/content
[60] (SRC-60) Xin Dong, Evgeniy Gabrilovich, Geremy Heitz, Wilko Horn, Ni Lao, Kevin Murphy, Thomas Strohmann, Shaohua Sun, Wei Zhang (2014). *Knowledge Vault: A Web-Scale Approach to Probabilistic Knowledge Fusion*. **KDD**. URL: https://doi.org/10.1145/2623330.2623623
[61] (SRC-61) Xiaoxin Yin, Jiawei Han, Philip S. Yu (2008). *Truth Discovery with Multiple Conflicting Information Providers on the Web*. **IEEE TKDE**. URL: https://doi.org/10.1109/TKDE.2007.190745
[62] (SRC-62) Krishna Kulkarni, Jan-Eike Michels (2012). *Temporal features in SQL:2011*. **SIGMOD Record 41(3)**. URL: https://doi.org/10.1145/2380776.2380786
[63] (SRC-63) Bernal Jiménez Gutiérrez, Yiheng Shu, Yu Gu, Michihiro Yasunaga, Yu Su (2024). *HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models*. **NeurIPS**. URL: https://arxiv.org/abs/2405.14831
[64] (SRC-64) Si-An Chen, Lesly Miculicich, Julian Martin Eisenschlos, Zifeng Wang, Zilong Wang, Yanfei Chen, Yasuhisa Fujii, Hsuan-Tien Lin, Chen-Yu Lee, Tomas Pfister (2024). *TableRAG: Million-Token Table Understanding with Language Models*. **NeurIPS**. URL: https://arxiv.org/abs/2410.04739
[65] (SRC-65) Boris Motik, Bernardo Cuenca Grau, Ian Horrocks, Zhe Wu, Achille Fokoue, Carsten Lutz (eds.) (2012). *OWL 2 Web Ontology Language Profiles (Second Edition)*. **W3C Recommendation**. URL: https://www.w3.org/TR/owl2-profiles/
[66] (SRC-66) Brandon T. Willard, Rémi Louf (2023). *Efficient Guided Generation for Large Language Models*. **arXiv**. URL: https://arxiv.org/abs/2307.09702
[67] (SRC-67) Edgar F. Codd (1970). *A Relational Model of Data for Large Shared Data Banks*. **Communications of the ACM 13(6)**. URL: https://doi.org/10.1145/362384.362685
[68] (SRC-68) Ernestas Vyšniauskas, Lina Nemuraitė (2006). *Transforming Ontology Representation from OWL to Relational Database*. **Information Technology and Control 35(3A)**. URL: https://itc.ktu.lt/index.php/ITC/article/view/11786
[69] (SRC-69) Oren Etzioni, Keith Golden, Daniel S. Weld (1994). *Tractable Closed World Reasoning with Updates*. **KR 1994 (extended in Artificial Intelligence 89(1-2), 1997)**. URL: https://doi.org/10.1016/S0004-3702(96)00026-4
[70] (SRC-70) Álvaro Cortés-Calabuig, Marc Denecker, Ofer Arieli, Maurice Bruynooghe (2007). *Approximate Query Answering in Locally Closed Databases*. **AAAI 2007**. URL: https://www.aaai.org/Papers/AAAI/2007/AAAI07-062.pdf
[71] (SRC-71) Simon Razniewski, Werner Nutt (2011). *Completeness of Queries over Incomplete Databases*. **PVLDB 4(11)**. URL: https://doi.org/10.14778/3402707.3402715
[72] (SRC-72) Fariz Darari, Werner Nutt, Giuseppe Pirrò, Simon Razniewski (2013). *Completeness Statements about RDF Data Sources and Their Use for Query Answering*. **ISWC 2013, LNCS 8218**. URL: https://doi.org/10.1007/978-3-642-41335-3_5
[73] (SRC-73) Luis Antonio Galárraga, Christina Teflioudi, Katja Hose, Fabian Suchanek (2013). *AMIE: Association Rule Mining under Incomplete Evidence in Ontological Knowledge Bases*. **WWW 2013**. URL: https://doi.org/10.1145/2488388.2488425
[74] (SRC-74) Grigoris Antoniou, David Billington, Guido Governatori, Michael J. Maher (2001). *Representation Results for Defeasible Logic*. **ACM Transactions on Computational Logic 2(2)**. URL: https://doi.org/10.1145/371316.371517
[75] (SRC-75) Xin Luna Dong, Laure Berti-Equille, Divesh Srivastava (2009). *Truth Discovery and Copying Detection in a Dynamic World*. **PVLDB 2(1)**. URL: https://doi.org/10.14778/1687627.1687691

---

## 7. Methodology Appendix: Herdr 7-에이전트 멀티모델 연구·교차 토론 및 감사 프로토콜

### 7.1 Herdr 멀티모델 연구 조직 구성
본 연구는 단일 LLM의 지식 편향과 스키마 설계 맹점을 극복하기 위해 Herdr(`herdr-core` + `herdr-app` GPUI 실시간 소통 대시보드 `research-hq`) 위에서 이기종 파운데이션 모델 7개 세션이 독립 워크트리와 공유 연구 보드를 통해 협업하는 다단계 파이프라인으로 수행되었다.

- **`Research_Manager` (`t4k`, Antigravity · Gemini 4 Carbon):** 전체 8단계 `/claude-deep-research` 파이프라인 설계, Herdr 전용 실시간 소통 UI(`research-hq` GPUI Mod) 구축, 1·2라운드 토론 의제 설계, 정본 원장(`sources.jsonl`, `evidence.jsonl`, `claims.jsonl`) 및 최종 보고서 통합.
- **`Researcher_1` (`t4d`, Claude Code · Opus 5.5):** 고전 온톨로지 공학(Methontology, NeOn, TOVE [2]) 및 최신 LLM4OL(ISWC 2023–2025 [6, 26, 27], SPIRES [7], OntoChat [30], AutoSchemaKG [32], Lippolis/OE-Assist/CQ4OE [31, 36, 37]), 4계층 온톨로지 품질 평가(OntoClean [1], OntoQA [5], OQuaRE [3], Burton-Jones [33], OOPS! [4, 28, 29]), LCWA 완전성 이론 [69, 71, 72] 및 SQLite 곱순서·LCWA 실행 검증(`R1_poc/r2_poc.py`).
- **`Researcher_2` (`t4f`, Antigravity · Gemini):** 관계형 이론 기반 중첩 Key-Value 딜레마 해소 [67], EAV vs 3NF vs 하이브리드 물리 설계 [47, 48, 68], Docs-to-RDB SOTA(Text-to-Table [10], EVAPORATE [11], DocETL [12], LOTUS [13], Palimpzest [14], ODIE [40], STable [41], Text2Schema [42]), 엔티티 정규화(EDC [44], Narayan [45], Peeters [46]) 및 스키마 진화(PRISM/PRISM++ [51, 52, 53]).
- **`Researcher_3` (`t4h`, Codex · GPT):** 엔터프라이즈 Text-to-SQL 벤치마크 및 에이전트(BIRD [17], Spider 2.0 [18], DIN-SQL [19], CHESS [20], CHASE-SQL [21], MAC-SQL [55], DAIL-SQL [56]), OBDA/Ontop R2RML 가상 지식그래프 [15, 16, 49, 50, 57], 시맨틱 레이어 효과 검증 [38, 39, 43, 54], 투영-술어 분리 및 PGlite 45건 교차 재현 테스트.
- **`Researcher_4` (`t4m`, Antigravity · Gemini 4):** LLM 및 KB 지식 충돌 분류·해결(Xu et al. [24], HoloClean [25], ConflictBank [58], Casini & Straccia [59], Knowledge Vault [60], TruthFinder [61], Antoniou et al. [74]), W3C PROV-O [9] 및 SQL:2011 Bitemporal 설계 [62], 구조화 RAG 패러다임 비교(GraphRAG [22], StructRAG [23], HippoRAG [63], TableRAG [64]).
- **`Researcher_5` (`t4n`, Claude Code · Sonnet):** End-to-End 6단계 아키텍처 설계, OWL 2 RL [65] + pySHACL [8] + Outlines [66] + PostgreSQL 16.2 / SQLite 3.45 실행 검증(`R5_poc` 28/28 통과 → 3대 결함 자체 폭로 → `R5_poc_v2` 47/47 통과 및 출처 복사 제어 [75]), Devil's Advocate 비평 및 경제적 손익분기 시뮬레이션(`econ.py`).
- **`Jr_Researcher` (`t4j`, Codex · GPT):** 5대 문헌 클러스터 75건 정본 서지·원문 수치·URL 교차 감사, 저자 철회 논문 적발·배제, 모델/분할 오귀속 교정 및 11종 오픈소스 라이선스·보관(archive) 상태 실사.

### 7.2 2라운드 교차 토론을 통해 실제로 교정된 4대 아키텍처 결함
1. **단일 축 `ORDER BY depth LIMIT 1` 폐기 (`R1 × R4 × R5`):** 다중 부모 DAG 및 다축(`Geo × Asset × Tier`) 교차 시 임의 행을 조용히 반환하는 버그를 SQLite 및 PostgreSQL에서 재현하고, 곱순서 파레토 지배 + 출처 기반 `rule_precedence` [74] + 적재 드라이런 `TIE_BLOCKED`로 교체했다.
2. **전역 CWA(`EXISTS / NOT EXISTS`) 및 주어 기준 PCA 폐기 (`R1 × R4 × R5`):** 미수집 일본·한국을 거래 불가로 오판하는 버그와 사실 0개 스위스를 미지로 오판하는 주어 기준 PCA [60, 73]의 한계를 규명하고, 목록 소유자 패턴 키 `coverage_statement` [71, 72] + 인간 승인 가드로 해결했다.
3. **스위스 `5.4%` 누출 vs 한국 `3.2%` 증발 동시 해결 (`R2 × R3 × R5`):** `R2` 초안의 비허용국 상속 노출과 `R3` 초안의 `is_allowed IS TRUE` 직접 사실 삭제를 상호 포렌식으로 적발하고, 공개 뷰에서는 `NOT_TRADABLE`/동률만 마스킹하는 `fee_pct_applicable`을, 가정 질문에는 격리된 `fn_whatif_fee`를 두어 47/47 테스트로 완결했다.
4. **`EXCLUDE`의 중복 지지 거부 및 오링크 무결성 통과 방어 (`R5`):** 동일 사실 타 문서 유입을 `CORROBORATION`(`origin_group` 독립 출처 집계 [75])으로 분기하고, DB 제약을 통과하는 LLM 오링크를 잡기 위해 Gate 0 원문 스팬 왕복 함의 검증을 추가했다.
