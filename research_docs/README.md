# Research Documentation Archive (`research_docs/`)

이 디렉터리는 본 저장소의 온톨로지 기반 KMS 설계·구축(`kms/v1/`, `kms/v2/`)과 연계된 심층 연구 보고서 및 검증 원장(JSONL)을 주제별 순번 디렉터리로 정리한 아카이브입니다.

> 코드베이스 버전(`kms/v1`, `kms/v2`)과의 혼동을 피하기 위해, 리서치 문서는 버전 번호 대신 **연구 순번 + 주제 슬러그(`01_*`, `02_*`)** 규칙으로 구분합니다.

## 연구 목록

| 순번 | 디렉터리 | 연구 주제 | 핵심 산출물 | 규모 및 검증 |
| :---: | :--- | :--- | :--- | :--- |
| **01** | [`01_ontology_rdb_kms_architecture/`](01_ontology_rdb_kms_architecture/) | **온톨로지 기반 Docs-to-RDB KMS & Text-to-SQL 아키텍처** *(기존 `deliverables/` 이관)* | [Markdown](01_ontology_rdb_kms_architecture/Ontology_RDB_KMS_Research_Report.md) · [HTML](01_ontology_rdb_kms_architecture/Ontology_RDB_KMS_Research_Report.html) · [PDF](01_ontology_rdb_kms_architecture/Ontology_RDB_KMS_Research_Report.pdf) | 75개 검증 출처, 13개 주장, 7인 Herdr 팀, PoC 3종 (`kms/v1`·`v2` 구현 기반) |
| **02** | [`02_ontology_evaluation_dataset_pipeline/`](02_ontology_evaluation_dataset_pipeline/) | **좋은 온톨로지의 기준, 순환 없는 평가 데이터셋 합성 및 자동 평가 파이프라인** | [Markdown](02_ontology_evaluation_dataset_pipeline/Ontology_Evaluation_Dataset_Pipeline_Report.md) · [HTML](02_ontology_evaluation_dataset_pipeline/Ontology_Evaluation_Dataset_Pipeline_Report.html) · [PDF](02_ontology_evaluation_dataset_pipeline/Ontology_Evaluation_Dataset_Pipeline_Report.pdf) | 71개 검증 출처, 78개 근거, 8개 주장, 9인 Herdr 팀, 읽기 전용 `v1`/`v2` DB 포렌식 및 PoC 5종 |

## 연구 간 연계 구조

1. **`01_ontology_rdb_kms_architecture`**
   - 비정형 문서에서 온톨로지(TBox/ABox)를 유도해 정규화 RDB·이행 폐포·시맨틱 뷰·PROV-O 출처·LCWA 완전성 진술로 적재하고, Text-to-SQL 및 결정론 우선 라우터로 질의하는 KMS 아키텍처 연구.
   - 실제 저장소의 `kms/v1/` 및 `kms/v2/` 구현의 설계 토대.
2. **`02_ontology_evaluation_dataset_pipeline`**
   - 구현된 `kms/v1`·`kms/v2` 및 실측 `out/v2_full/kms.db` 감사에서 출발하여, 도메인에 무관한 **좋은 온톨로지의 정량 기준(`OntoScore-v2.1` + `CorpusFit-Bench` 2계층 게이트 + 3항 MDL)**, TBox 유출을 원천 차단하는 **평가 데이터셋 합성·품질 게이트(`OntoBench-Gen/QC`, 8대 보편 아키타입, Cold-Start `SNI`)**, **2×5 요인 Ablation**, **4계층 채점기(`OntoJudge-v2`) 및 `F0–F6` 실패 원인 귀속 워터폴**을 명세.

## 각 연구 디렉터리 공통 파일 구조

- `*_Report.md` — 원문 마크다운 보고서
- `*_Report.html` — 브라우저 열람용 스타일링 HTML 보고서
- `*_Report.pdf` — 인쇄 및 공유용 PDF 보고서
- `sources.jsonl` — 서지·URL·검증 상태가 기록된 정규 출처 원장
- `evidence.jsonl` — 문헌·실증 DB 포렌식 단위 근거 원장
- `claims.jsonl` — 다중 독립 출처로 교차 검증된 핵심 주장 원장
- `run_manifest.json` — 연구 가정, 팀 토폴로지, 제외/보류 감사 이력 매니페스트
