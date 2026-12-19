"""Pipeline versions. Owner: Manager.

Each version package (kms.v1, kms.v2) exposes the same four functions; everything
else (ingest, store/gatekeeper, llm, models, eval, viz) is shared core code.

    induce_tbox(conn) -> TBox
    extract_chunk(chunk, tbox) -> ExtractionResult
    canonicalize(results, conn) -> list[ExtractionResult]
    answer(conn, question, log=True) -> Answer     # Answer.trace carries per-stage timings
"""
from __future__ import annotations

import importlib
from types import ModuleType

VERSIONS = {
    "v1": "금융 시드 TBox + LLM 확장, 3단계 순차 라우터 (T1 사실 → T2 Text-to-SQL → T3 검색)",
    "rag": "베이스라인: 온톨로지 없이 청크 검색 + LLM 1회 (v2와 같은 검색기·프롬프트·예산)",
    "v2": "도메인 중립 상위 온톨로지 + 코퍼스 기반 TBox 생성, 일괄 근거 수집 + LLM 1회 라우터(3초 목표)",
}


def load(ver: str) -> ModuleType:
    if ver not in VERSIONS:
        raise ValueError(f"unknown version {ver!r}; choose from {sorted(VERSIONS)}")
    return importlib.import_module(_MODULES.get(ver, f"kms.{ver}"))


_MODULES = {"rag": "kms.baselines.rag"}   # answer-only system (reads the chunk table of any built DB)
