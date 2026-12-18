# Engineer_3 — Ingestion Plane (kms/ingest/)
먼저 TASKS/COMMON.md 수행.
## 해야 할 일
- `kms/ingest/pdf.py: parse_pdf(path) -> (Document, list[Chunk])` (pymupdf 사용, `import pymupdf`)
  - doc_id=`D{번호:02d}`, doc_type/topic은 파일명에서(`교육자료_매매제도(KRX)_테스트용.pdf` → doc_type='교육자료', topic='매매제도(KRX)').
  - 문서 full text = 페이지 텍스트를 `'\n\f\n'`로 연결. chunk.char_start/end는 이 full text 기준 오프셋 (chunk.text == full_text[start:end] 보장, 테스트로 검증).
  - 블록 단위(`page.get_text("dict")`/`"blocks"`)로 분할, 폰트 크기·굵기로 heading 판별 → section_path 유지. `page.find_tables()`로 표 감지 시 kind='table', text는 마크다운 표.
  - 너무 짧은 조각은 병합, 너무 긴 건 ~1200자 내외 분할(문장 경계).
- **스캔 페이지**: 페이지 텍스트 < 80자 & 이미지 있음 → NEEDS_OCR. `ocr=True`이고 LLM 가능하면 `pymupdf` 렌더(dpi 150 png) → `get_llm().ocr_image()` → kind='ocr', source='ocr' chunk. offline(OfflineCacheMiss)이면 건너뛰고 stats에 기록. 현황: D09 22쪽 전부, D10 3쪽 전부, D07 5쪽, D01/D03/D08 2쪽씩.
- `kms/ingest/pipeline.py: ingest_all(pdf_dir, conn, ocr=True) -> dict` — document/chunk/chunk_fts 적재(idempotent: 같은 sha256면 스킵, 바뀌면 교체), pipeline_run 기록. stats: 문서별 pages/chunks/ocr_pages/needs_ocr_pages.
  - DB 연결은 Engineer_4의 `kms.store.db.connect`가 생기기 전까진 `sqlite3.connect` + `kms/schema.sql` executescript로 테스트.
- `tests/ingest/`: 오프셋 왕복, 문서 10개 파싱, 표 감지(D05는 표 위주), 스캔 감지(D09).
- 결과 요약(문서별 청크 수, 표 수, OCR 필요 쪽수)을 notes/ENGINEER_3.md에.
