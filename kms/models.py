"""Shared data contracts (v1). Owner: Manager. Engineers import, never redefine."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

XSD = Literal["xsd:string", "xsd:decimal", "xsd:integer", "xsd:time", "xsd:date", "xsd:boolean", "xsd:duration"]
Route = Literal["NEW", "IDEMPOTENT_REPLAY", "CORROBORATION", "SPECIFICITY_OVERRIDE", "SUPERSEDE", "CONFLICT"]


# ───────── Ingestion (E3 produces) ─────────
class Document(BaseModel):
    doc_id: str                      # 'D01'..'D10'
    title: str
    filename: str
    path: str
    doc_type: str                    # '교육자료' | '업무매뉴얼'
    topic: Optional[str] = None
    sha256: str
    page_count: int


class Chunk(BaseModel):
    chunk_id: str                    # '{doc_id}:p{page:03d}:{seq:03d}'
    doc_id: str
    page: int
    seq: int
    kind: Literal["heading", "paragraph", "table", "list", "ocr"]
    section_path: list[str] = Field(default_factory=list)
    text: str
    char_start: int
    char_end: int
    source: Literal["text", "ocr"] = "text"


# ───────── Ontology (E1 produces) ─────────
class OntoClass(BaseModel):
    class_id: str                    # CamelCase
    label_ko: str
    parent_id: Optional[str] = None
    definition: Optional[str] = None
    rigidity: Literal["rigid", "anti-rigid", "non-rigid"] = "rigid"
    origin: Literal["seed", "induced"] = "induced"


class OntoProperty(BaseModel):
    prop_id: str                     # camelCase
    label_ko: str
    kind: Literal["object", "datatype"]
    domain: Optional[str] = None
    range: str                       # class_id or XSD
    transitive: bool = False
    functional: bool = False
    definition: Optional[str] = None
    origin: Literal["seed", "induced"] = "induced"


class TBox(BaseModel):
    classes: list[OntoClass]
    properties: list[OntoProperty]
    domain_hint: str = ""
    competency_questions: list[str] = Field(default_factory=list)
    approval: Literal["", "APPROVED", "AUTO", "FALLBACK"] = ""


# ───────── Extraction (E1 produces, E4 consumes) ─────────
class EntityRef(BaseModel):
    label: str                       # surface form as in text
    class_id: str
    canonical_label: Optional[str] = None   # filled by canonicalizer
    entity_id: Optional[str] = None         # filled by canonicalizer ('{class_id}:{slug}')


class Evidence(BaseModel):
    chunk_id: str
    quote: str                       # MUST be exact substring of chunk.text


class ClaimCandidate(BaseModel):
    subject: EntityRef
    prop_id: str
    object: Optional[EntityRef] = None      # object property
    value_text: Optional[str] = None        # datatype property
    value_num: Optional[float] = None
    unit: Optional[str] = None
    scope: str = ""                         # short normalized qualifier, '' if none
    condition_text: Optional[str] = None    # residual "단, ..." text
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    evidence: Evidence
    confidence: float = 0.5
    extractor: str = "rule"                 # 'llm:<model>' | 'rule'


class CoverageCandidate(BaseModel):
    owner: EntityRef
    prop_id: str
    scope: str = ""
    is_exhaustive: bool
    evidence: Evidence


class ExtractionResult(BaseModel):
    claims: list[ClaimCandidate] = Field(default_factory=list)
    coverage: list[CoverageCandidate] = Field(default_factory=list)
    part_of: list[tuple[str, str]] = Field(default_factory=list)  # (child_entity_id, parent_entity_id)


# ───────── Gatekeeper (E4 produces) ─────────
class GateDecision(BaseModel):
    route: Optional[Route] = None           # None when rejected
    claim_id: Optional[str] = None
    rejected_reason: Optional[str] = None
    detail: str = ""


# ───────── Query plane (Manager) ─────────
class Citation(BaseModel):
    doc_id: str
    doc_title: str
    page: int
    chunk_id: str
    quote: str
    claim_id: Optional[str] = None


class Answer(BaseModel):
    question: str
    answer: str
    status: Literal["OK", "UNKNOWN", "CONFLICT", "PARTIAL"] = "OK"
    tier: str                               # 'T1-facts' | 'T2-sql' | 'T3-retrieval'
    sql: Optional[str] = None
    citations: list[Citation] = Field(default_factory=list)
    trace: dict = Field(default_factory=dict)
