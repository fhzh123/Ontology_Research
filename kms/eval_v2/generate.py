"""OntoBench-Gen: Ontology-blind, domain-neutral candidate dataset generator (EVAL2, Finding 4).

Owner: Engineer_7 (t5c).

Firewall guarantees (verified by ``tests/eval_v2/test_firewall.py``):
- Opens the corpus EXCLUSIVELY via ``kms.eval_v2.corpus.open_corpus`` (SQLite authorizer
  denies all ontology/ABox tables).
- Never imports ``kms.v1``, ``kms.v2``, ``kms.store``, ``kms.ontology``, ``kms.extract``,
  ``kms.query``, or ``kms.versions``.
- Zero domain-specific vocabulary hardcoded (works across finance, HR/leave policies,
  legal/compliance manuals, IT SOPs, etc.).

Pipeline stages:
1. Domain-neutral anchor detection (quantity/time, closure/enumeration, procedure,
   hierarchy/membership, exception/revision).
2. Surface mention normalization and cross-chunk bridge graph construction
   (bridge_entity, hierarchy, tension, procedure_chain, complete_scope).
3. Document-proportional quota planner for A1-A8 (report target formula T, 5T candidates,
   min 3*5 for docs >= 20 body chunks, <= 20% cap per doc when >= 5 docs).
4. Generator LLM (``roles.get_role_llm('generator')``) produces candidate question +
   structured answer record from local anchor context only; Python code grounds and
   verifies exact ``chunk.text[start:end] == text`` offsets and conditional rules.
5. Full-corpus BM25 top-20 ``neg_certificate`` attached to every A6 and A8 candidate
   (labels left ``None`` for OntoBench-QC G3).
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from kms.eval_v2.corpus import corpus_hash, open_corpus
from kms.eval_v2.nugget_spec import SPEC_KO, norm_text
from kms.eval_v2.roles import get_role_llm, role_spec

# ───────── Constants ─────────
ARCHETYPES: tuple[str, ...] = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8")

ARCHETYPE_WEIGHTS: dict[str, float] = {
    "A1": 0.12,  # single typed value precision
    "A2": 0.14,  # taxonomy / mereology inheritance (parent masked)
    "A3": 0.16,  # multi-condition join / partial constraint violation
    "A4": 0.12,  # procedure order & prerequisites
    "A5": 0.12,  # complete enumeration / aggregation
    "A6": 0.12,  # closed-scope negation (LCWA)
    "A7": 0.10,  # cross-doc conflict / revision
    "A8": 0.12,  # near-miss UNKNOWN abstain
}

ExpectedState = Literal[
    "ANSWERABLE",
    "PARTIAL_CONSTRAINT_VIOLATION",
    "CONFLICTING_SOURCES",
    "LCWA_NEGATIVE",
    "UNKNOWN_ABSTAIN",
]
NuggetKind = Literal["value", "time", "date", "state", "count", "entity", "step", "text"]
Comparator = Literal["eq", "ge", "le", "range"]

# ───────── Domain-neutral anchor regexes (Korean + English, spaced or unspaced) ─────────
_RE_TIME_RANGE = re.compile(
    r"(?<![\d:])\d{1,2}\s*[:시]\s*\d{0,2}분?\s*[~∼～\-]\s*(?:익일|다음날)?\s*\d{1,2}\s*[:시]\s*\d{0,2}분?"
)
_RE_TIME_POINT = re.compile(r"(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d|(?<![\d])(?:[01]?\d|2[0-3])시\s*[0-5]?\d분")
_RE_PERCENT = re.compile(r"[±+\-]?\d+(?:\.\d+)?\s*%")
_RE_AMOUNT = re.compile(
    r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:원|만원|억원|천원|달러|엔|위안|유로)"
    r"|\b(?:USD|EUR|JPY|CNY|HKD|GBP|KRW)\s*\d[\d,]*(?:\.\d+)?"
)
_RE_DURATION_COUNT = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)?\s*(?:영업일|일|개월|년|주|시간|분|초|회|건|개|명|배|종|곳)"
    r"|T\s*\+\s*\d+"
)
_RE_DATE = re.compile(
    r"20\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}일?|\b\d{2}\.\d{2}\.\d{2}\b"
)

_RE_CLOSURE_CUE = re.compile(
    r"총\s*\d+\s*(?:개|종|가지|건|명|곳|단계)"
    r"|다음(?:에|과)?\s*(?:한함|한해|한하여|만|같다|각\s*호)"
    r"|에\s*한(?:함|해|하여|정)"
    r"|(?:만|에만|에서만)\s*(?:가능|허용|적용|인정|지급|제공|발급|사용|이용)"
    r"|(?:이외|외)(?:에는|는)?\s*(?:불가|제외|금지|제한)"
    r"|해당\s*(?:없음|안\s*됨)|전용|한정"
)
_RE_ILLUSTRATIVE_STRICT = re.compile(
    r"예시|예\)|예를\s*들|예\s*[:：]|\bex\.?|\be\.g\.|대표적(?:인|으로)|비롯한|이외에도|따위",
    re.I,
)
_RE_OPEN_ETC = re.compile(r"(?:^|[\s,)가-힣A-Za-z0-9])등(?:이|을|에|의|으로|과|와|은|는|[\s.,)\]]|$)")
_RE_CONFLICT_PHRASE = re.compile(r"충돌|모순|상충|엇갈|다르게\s*적혀|서로\s*다르|일치하지")
_RE_DIFF_SCOPE_ADMISSION = re.compile(
    r"서로\s*다른\s*(?:시장|시스템|기관|대상|직군|유형|지역|거래소|항목|부서|제도|매체)"
    r"|하나는\s*.{1,30}다른\s*하나는|대조하는|각각\s*.{1,25}와"
)
_RE_TITLE_PARENS = re.compile(r"\(([^()]{1,24})\)")
_RE_ENUM_BULLET = re.compile(r"(?:^|\n)\s*(?:[-·•▷▶◆*]|\d+[.)]|[①-⑩])\s*\S")
_RE_TABLE_ROW = re.compile(r"(?:^|\n)\s*\|.+\|")

_RE_PROC_STEP = re.compile(r"(?:^|\n)\s*(?:(\d{1,2})\s*[.)]|([①-⑩])|STEP\s*\d+|\d+\s*단계)\s*\S", re.I)
_RE_PROC_CUE = re.compile(
    r"절차|단계|순서|프로세스|선행|사전(?:에)?|먼저|완료\s*후|승인\s*(?:후|필요|받아야)|거쳐|신청\s*방법|발급\s*방법|→"
)

_RE_HIER_CUE = re.compile(
    r"에\s*속하|에\s*포함|에\s*해당|의\s*하위|의\s*일부|의\s*종류|로\s*구분|으로\s*나뉜"
    r"|중\s*(?:선정|일부|하나)|편입|분류|유형|범위|구분\s*[:：]|종류\s*[:：]"
)

_RE_EXCEPT_CUE = re.compile(
    r"(?:^|\s|\()단\s*[,，.]|※|예외(?:적|로|사항)?|불구\s*하고|제외\s*(?:하고|하며|된다|됨)"
    r"|초과\s*시|미만\s*시|이상\s*(?:일\s*경우|시|인\s*경우)|조건|자격|요건|경우에\s*한"
)
_RE_REVISION_CUE = re.compile(
    r"폐지|변경|개정|신설|시행(?:일|부터|예정)?|종료|기존|이전|이후\s*부터|전환|대체|인상|인하|확대|축소"
)

# Domain-neutral Korean stopwords & postpositions for mention extraction / BM25
_POSTPOSITIONS = (
    "에서는", "에서도", "으로는", "으로도", "에게는", "에게도", "까지는", "부터는",
    "에서", "으로", "에게", "까지", "부터", "이다", "이며", "이고", "하는", "한다",
    "되는", "된다", "있는", "없는", "경우", "대한", "관련", "기준", "이상", "이하",
    "미만", "초과", "이내", "이후", "이전",
    "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과", "도", "만", "및", "등", "별", "시", "중", "내",
)

_STOP_MENTIONS = frozenset({
    "구분", "내용", "항목", "참고", "예시", "비고", "개요", "특징", "요약", "기타", "기준", "안내",
    "유의사항", "주의사항", "테스트용", "교육자료", "업무매뉴얼", "매뉴얼", "규정", "지침",
    "방법", "절차", "적용", "가능", "불가", "대상", "조건", "예외", "사항", "경우", "종류",
    "유형", "범위", "일정", "시간", "기간", "금액", "비율", "횟수", "한도", "확인", "필요",
    "진행", "처리", "선택", "입력", "클릭", "화면", "메뉴", "버튼", "다음", "아래", "위",
    "해당", "관련", "전체", "기본", "일반", "상세", "설명", "표시", "제공", "이용", "사용",
    "col1", "col2", "col3", "col4", "col5", "br",
})

_RE_ACRONYM = re.compile(r"\b[A-Z][A-Za-z0-9#+]{1,10}\b")
_RE_KO_TOKEN = re.compile(r"[가-힣]{2,12}")
_RE_ALNUM_TOKEN = re.compile(r"[A-Za-z0-9가-힣]{2,}")
_RE_NUM_SIG = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:%|원|만원|억원|일|개월|년|회|건|시간|분|:\d{2})?")


# ───────── Data structures ─────────
@dataclass(frozen=True)
class ChunkRec:
    chunk_id: str
    doc_id: str
    doc_title: str
    page: int
    seq: int
    kind: str
    section_path: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class AnchorHit:
    chunk_id: str
    anchor_type: str  # quantity_time | closure_list | procedure | hierarchy | exception_revision
    start: int
    end: int
    matched: str


@dataclass
class BridgeEdge:
    src: str
    dst: str
    edge_type: str  # bridge_entity | hierarchy | tension | procedure_chain | complete_scope
    weight: float
    shared_mentions: tuple[str, ...] = ()


@dataclass
class CandidateSlot:
    archetype: str
    doc_id: str
    anchor_chunk_id: str
    anchor_type: str
    context_chunk_ids: list[str]
    bridge_hint: str = ""


# ───────── LLM structured output schema ─────────
class _LLMSpan(BaseModel):
    sid: str
    chunk_id: str
    text: str


class _LLMNugget(BaseModel):
    nid: str
    kind: NuggetKind
    value: str
    unit: str | None = None
    comparator: Comparator | None = None
    polarity: Literal["pos", "neg"] = "pos"
    vital: bool = True
    span_ids: list[str] = Field(default_factory=list)


class _LLMScope(BaseModel):
    subject: str
    predicate: str
    as_of: str | None = None
    conditions: list[str] = Field(default_factory=list)


class _LLMGeneratedItem(BaseModel):
    question: str
    scope: _LLMScope
    expected_state: ExpectedState
    reference_answer: str
    nuggets: list[_LLMNugget] = Field(default_factory=list)
    spans: list[_LLMSpan] = Field(default_factory=list)
    proof_groups: list[list[str]] = Field(default_factory=list)
    # Internal self-verification fields (validated in Python, never emitted as top-level record keys)
    a7_same_scope: bool | None = None
    a7_same_scope_reason: str | None = None
    a6_is_exhaustive_list: bool | None = None


def _doc_scope_tags(doc_title: str) -> set[str]:
    """Extract normalized parenthetical scope tags from a document title (domain-neutral)."""
    tags: set[str] = set()
    for grp in _RE_TITLE_PARENS.findall(doc_title or ""):
        for part in re.split(r"[,/·&\s]+", grp):
            tok = unicodedata.normalize("NFKC", part).strip().lower()
            if len(tok) >= 2 and tok not in _STOP_MENTIONS:
                tags.add(tok)
    return tags


def _has_disjoint_doc_scopes(ch_a: ChunkRec, ch_b: ChunkRec) -> bool:
    """True when two chunks belong to different documents with mutually exclusive parenthetical scope tags.

    Example (domain-neutral): ``규정(정규직)`` vs ``규정(계약직)`` or ``매매제도(A)`` vs ``매매제도(B)``.
    Even if one document mentions the other in a comparison footnote, the two documents govern
    distinct scopes unless an explicit revision/supersede marker is present.
    """
    if ch_a.doc_id == ch_b.doc_id:
        return False
    tags_a = _doc_scope_tags(ch_a.doc_title)
    tags_b = _doc_scope_tags(ch_b.doc_title)
    if not tags_a or not tags_b or (tags_a & tags_b):
        return False
    return True


_RE_SPEC_NUM = re.compile(r"^-?\d+(?:\.\d+)?$")
_RE_SPEC_INT = re.compile(r"^\d+$")
_RE_SPEC_TIME = re.compile(r"^(?:[01]\d|2[0-4]):[0-5]\d(?:-(?:[01]\d|2[0-4]):[0-5]\d)?$")
_RE_SPEC_DATE = re.compile(r"^(?:\d{4}-)?(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$")
_RE_SPEC_NEG_SUFFIX = re.compile(r"(?:불가능|불가|[xX])$")
_RE_SPEC_SENTENCE = re.compile(r"(?:입니다|합니다|됩니다|한다|된다|이다)[.!?]?$")
_RE_PSEUDO_CATEGORY = re.compile(r"(?:불가능한|가능한|안\s*되는|되지\s*않는|않는|없는|하는|받는)\s+\S+$")
_SPEC_STATES = frozenset({"ALLOWED", "DISALLOWED", "CONFLICT", "UNKNOWN"})


def validate_nugget_format(nugget: dict[str, Any]) -> str | None:
    """Validate a nugget's (kind, value, unit) against ``nugget_spec.SPEC_KO``.

    Returns an error description string on violation, or ``None`` if valid.
    """
    kind = (nugget.get("kind") or "").lower()
    val = (nugget.get("value") or "").strip()
    if not val:
        return "empty_value"
    if kind == "value":
        if not _RE_SPEC_NUM.match(val):
            return f"value_not_numeric({val!r})"
    elif kind == "count":
        if not _RE_SPEC_INT.match(val):
            return f"count_not_integer({val!r})"
    elif kind == "time":
        if not _RE_SPEC_TIME.match(val):
            return f"time_invalid_format({val!r})"
    elif kind == "date":
        if not _RE_SPEC_DATE.match(val):
            return f"date_invalid_format({val!r})"
    elif kind == "state":
        if val not in _SPEC_STATES:
            return f"state_invalid_enum({val!r})"
    elif kind in ("entity", "step"):
        if len(val) > 15:
            return f"{kind}_too_long({len(val)}>15)"
        if _RE_SPEC_NEG_SUFFIX.search(val):
            return f"{kind}_neg_suffix_use_polarity({val!r})"
        if _RE_SPEC_SENTENCE.search(val):
            return f"{kind}_sentence_form({val!r})"
    elif kind == "text":
        if len(val) > 25:
            return f"text_too_long({len(val)}>25)"
        if _RE_SPEC_NEG_SUFFIX.search(val):
            return f"text_neg_suffix_use_polarity({val!r})"
    else:
        return f"unknown_kind({kind!r})"
    return None


def _content_tokens(text: str) -> list[str]:
    """Domain-neutral normalized content tokens (postpositions stripped)."""
    out: list[str] = []
    for raw in _RE_ALNUM_TOKEN.findall(unicodedata.normalize("NFKC", text or "").lower()):
        nm = _normalize_mention(raw)
        if len(nm) >= 2:
            out.append(nm)
    return out


def _is_question_restatement(question: str, answer_val: str) -> bool:
    """True when an A2 answer entity merely restates words already in the question."""
    q_norm = norm_text(question)
    v_norm = norm_text(answer_val)
    if not q_norm or len(v_norm) < 2:
        return False
    if v_norm in q_norm:
        return True
    v_toks = _content_tokens(answer_val)
    if len(v_toks) >= 2:
        q_tok_blob = norm_text(" ".join(_content_tokens(question)))
        hits = sum(1 for t in v_toks if t in q_tok_blob or t in q_norm)
        if hits / len(v_toks) >= 0.6:
            return True
    if len(v_norm) >= 4:
        v_bi = {v_norm[i : i + 2] for i in range(len(v_norm) - 1)}
        q_bi = {q_norm[i : i + 2] for i in range(len(q_norm) - 1)}
        if v_bi and len(v_bi & q_bi) / len(v_bi) >= 0.65:
            return True
    return False


def _a2_entity_check(
    question: str,
    nuggets: list[dict[str, Any]],
    grounded_spans: list[dict[str, Any]],
    chunks_by_id: dict[str, ChunkRec],
) -> tuple[str | None, list[str]]:
    """Validate A2 answer entities: no leak into question, no question restatement, explicit in source."""
    source_parts: list[str] = []
    for sp in grounded_spans:
        source_parts.append(sp["text"])
        ch = chunks_by_id.get(sp["chunk_id"])
        if ch is not None:
            source_parts.extend(ch.section_path)
            source_parts.append(ch.text)
    source_norm = norm_text(" ".join(source_parts))

    leaked: list[str] = []
    for n in nuggets:
        if not n.get("vital", True):
            continue
        kind = (n.get("kind") or "").lower()
        val = (n.get("value") or "").strip()
        if not val:
            continue
        if kind == "entity" or (kind == "text" and len(val) <= 15):
            vn = norm_text(val)
            if len(vn) >= 2 and vn in norm_text(question):
                leaked.append(val)
    if leaked:
        return "a2_answer_entity_in_question", leaked

    for n in nuggets:
        if not n.get("vital", True):
            continue
        kind = (n.get("kind") or "").lower()
        val = (n.get("value") or "").strip()
        if not val or kind != "entity":
            continue
        if _RE_PSEUDO_CATEGORY.search(val):
            return "a2_pseudo_category_entity", [val]
        if _is_question_restatement(question, val):
            return "a2_entity_restates_question", [val]
        vn = norm_text(val)
        if vn and vn not in source_norm:
            v_toks = _content_tokens(val)
            matched = sum(1 for t in v_toks if t in source_norm)
            if not v_toks or matched / len(v_toks) < 0.6:
                return "a2_entity_not_explicit_in_source", [val]
    return None, []


def _a2_leaked_entities(question: str, nuggets: list[dict[str, Any]]) -> list[str]:
    """Return answer entity strings from A2 vital nuggets that leaked verbatim into ``question``."""
    q_norm = norm_text(question)
    if not q_norm:
        return []
    leaked: list[str] = []
    for n in nuggets:
        if not n.get("vital", True):
            continue
        kind = (n.get("kind") or "").lower()
        val = (n.get("value") or "").strip()
        if not val:
            continue
        if kind == "entity" or (kind == "text" and len(val) <= 15):
            vn = norm_text(val)
            if len(vn) >= 2 and vn in q_norm:
                leaked.append(val)
    return leaked


def is_illustrative_list(text: str) -> bool:
    """True when text marks an example/non-exhaustive list that cannot prove LCWA closure (A6)."""
    if not text:
        return True
    if _RE_ILLUSTRATIVE_STRICT.search(text):
        return True
    if _RE_OPEN_ETC.search(text) and not _RE_CLOSURE_CUE.search(text):
        return True
    return False


# ───────── Corpus loading (firewalled) ─────────
def load_corpus_chunks(corpus_path: Path | str) -> tuple[list[ChunkRec], dict[str, str]]:
    """Load documents and chunks exclusively through ``open_corpus`` (firewalled)."""
    with closing(open_corpus(Path(corpus_path))) as conn:
        docs = {
            r["doc_id"]: r["title"]
            for r in conn.execute("SELECT doc_id, title FROM document ORDER BY doc_id")
        }
        rows = conn.execute(
            "SELECT chunk_id, doc_id, page, seq, kind, section_path, text "
            "FROM chunk ORDER BY doc_id, page, seq, chunk_id"
        ).fetchall()
    chunks: list[ChunkRec] = []
    for r in rows:
        try:
            sp = tuple(json.loads(r["section_path"] or "[]"))
        except (ValueError, TypeError):
            sp = ()
        chunks.append(
            ChunkRec(
                chunk_id=r["chunk_id"],
                doc_id=r["doc_id"],
                doc_title=docs.get(r["doc_id"], r["doc_id"]),
                page=int(r["page"]),
                seq=int(r["seq"]),
                kind=r["kind"],
                section_path=sp,
                text=r["text"] or "",
            )
        )
    return chunks, docs


# ───────── Stage 1: Domain-neutral anchor detection ─────────
def detect_anchors(chunks: list[ChunkRec]) -> dict[str, list[AnchorHit]]:
    """Detect domain-neutral anchors across all body chunks. Returns chunk_id -> AnchorHits."""
    by_chunk: dict[str, list[AnchorHit]] = {}
    for ch in chunks:
        if ch.kind == "heading" or len(ch.text.strip()) < 15:
            continue
        txt = ch.text
        hits: list[AnchorHit] = []

        # 1. quantity_time
        for pat in (_RE_TIME_RANGE, _RE_TIME_POINT, _RE_PERCENT, _RE_AMOUNT, _RE_DURATION_COUNT, _RE_DATE):
            m = pat.search(txt)
            if m:
                hits.append(AnchorHit(ch.chunk_id, "quantity_time", m.start(), m.end(), m.group(0)))
                break

        # 2. closure_list (strict exhaustive cue vs general enumeration/table)
        m_cl = _RE_CLOSURE_CUE.search(txt)
        if m_cl and not _RE_ILLUSTRATIVE_STRICT.search(txt):
            hits.append(AnchorHit(ch.chunk_id, "closure_list", m_cl.start(), m_cl.end(), f"strict:{m_cl.group(0)}"))
        else:
            bullets = list(_RE_ENUM_BULLET.finditer(txt))
            trows = list(_RE_TABLE_ROW.finditer(txt))
            if len(bullets) >= 3:
                hits.append(AnchorHit(ch.chunk_id, "closure_list", bullets[0].start(), bullets[-1].end(), "enum_list"))
            elif len(trows) >= 5:  # header + sep + >=3 data rows
                hits.append(AnchorHit(ch.chunk_id, "closure_list", trows[0].start(), trows[-1].end(), "table_list"))

        # 3. procedure (numbered steps >= 2 OR explicit procedure/prerequisite cue + structure)
        steps = list(_RE_PROC_STEP.finditer(txt))
        m_pr = _RE_PROC_CUE.search(txt)
        sec_joined = " ".join(ch.section_path)
        if len(steps) >= 2:
            hits.append(AnchorHit(ch.chunk_id, "procedure", steps[0].start(), steps[-1].end(), "numbered_steps"))
        elif m_pr and (steps or _RE_PROC_CUE.search(sec_joined) or "→" in txt):
            hits.append(AnchorHit(ch.chunk_id, "procedure", m_pr.start(), m_pr.end(), m_pr.group(0)))

        # 4. hierarchy (membership / taxonomy / section nesting with list/classification)
        m_hi = _RE_HIER_CUE.search(txt)
        if m_hi:
            hits.append(AnchorHit(ch.chunk_id, "hierarchy", m_hi.start(), m_hi.end(), m_hi.group(0)))
        elif len(ch.section_path) >= 2 and (len(_RE_ENUM_BULLET.findall(txt)) >= 2 or ":" in txt):
            hits.append(AnchorHit(ch.chunk_id, "hierarchy", 0, min(len(txt), 40), "nested_section"))

        # 5. exception_revision
        m_ex = _RE_EXCEPT_CUE.search(txt)
        m_rv = _RE_REVISION_CUE.search(txt)
        if m_rv:
            hits.append(AnchorHit(ch.chunk_id, "exception_revision", m_rv.start(), m_rv.end(), f"rev:{m_rv.group(0)}"))
        elif m_ex:
            hits.append(AnchorHit(ch.chunk_id, "exception_revision", m_ex.start(), m_ex.end(), f"exc:{m_ex.group(0)}"))

        if hits:
            by_chunk[ch.chunk_id] = hits
    return by_chunk


# ───────── Stage 2: Mention normalization & chunk bridge graph ─────────
def _normalize_mention(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw).strip().lower()
    s = re.sub(r"^[\d①-⑩Ⅰ-Ⅻ\s.)\-·•▷▶◆※]+", "", s)
    s = re.sub(r"[\s()\[\]{}<>\"'·•,:;!?]+", "", s)
    for post in _POSTPOSITIONS:
        if len(s) > len(post) + 1 and s.endswith(post):
            s = s[: -len(post)]
            break
    return s


def extract_mentions(chunk: ChunkRec) -> set[str]:
    """Extract normalized domain-neutral surface mentions from headings and body text."""
    out: set[str] = set()
    sources = list(chunk.section_path) + [chunk.text]
    for src in sources:
        for m in _RE_ACRONYM.findall(src):
            nm = _normalize_mention(m)
            if len(nm) >= 2 and nm not in _STOP_MENTIONS:
                out.add(nm)
        for m in _RE_KO_TOKEN.findall(src):
            nm = _normalize_mention(m)
            if 2 <= len(nm) <= 10 and nm not in _STOP_MENTIONS:
                out.add(nm)
    return out


def _numeric_signatures(text: str) -> set[str]:
    return {re.sub(r"\s+", "", m.group(0)) for m in _RE_NUM_SIG.finditer(text)}


def build_bridge_graph(
    chunks: list[ChunkRec],
    anchors: dict[str, list[AnchorHit]],
) -> dict[str, list[BridgeEdge]]:
    """Construct cross-chunk bridge graph from normalized mentions and anchor signals."""
    body_chunks = [c for c in chunks if c.kind != "heading" and len(c.text.strip()) >= 15]
    if not body_chunks:
        return {}

    n_docs = len(body_chunks)
    chunk_mentions: dict[str, set[str]] = {}
    df: Counter[str] = Counter()
    for ch in body_chunks:
        ms = extract_mentions(ch)
        chunk_mentions[ch.chunk_id] = ms
        for m in ms:
            df[m] += 1

    # Keep informative mentions (not hapax, not ubiquitous boilerplate)
    max_df = max(3, int(0.35 * n_docs))
    idf: dict[str, float] = {}
    postings: dict[str, list[str]] = defaultdict(list)
    for ch in body_chunks:
        kept = {m for m in chunk_mentions[ch.chunk_id] if 2 <= df[m] <= max_df}
        chunk_mentions[ch.chunk_id] = kept
        for m in kept:
            postings[m].append(ch.chunk_id)
    for m, cids in postings.items():
        idf[m] = math.log((n_docs + 1.0) / (len(cids) + 1.0)) + 1.0

    by_id = {c.chunk_id: c for c in body_chunks}
    anchor_types: dict[str, set[str]] = {
        cid: {h.anchor_type for h in hs} for cid, hs in anchors.items()
    }
    has_revision: dict[str, bool] = {
        cid: any(h.matched.startswith("rev:") for h in hs) for cid, hs in anchors.items()
    }
    nums_by_chunk: dict[str, set[str]] = {
        c.chunk_id: _numeric_signatures(c.text) for c in body_chunks
    }

    adj: dict[str, list[BridgeEdge]] = defaultdict(list)

    # 1. Procedure chain edges (adjacent chunks in same doc/page+1)
    by_doc: dict[str, list[ChunkRec]] = defaultdict(list)
    for ch in body_chunks:
        by_doc[ch.doc_id].append(ch)
    for doc_chunks in by_doc.values():
        for i in range(len(doc_chunks) - 1):
            u, v = doc_chunks[i], doc_chunks[i + 1]
            if v.page - u.page <= 1:
                u_proc = "procedure" in anchor_types.get(u.chunk_id, set())
                v_proc = "procedure" in anchor_types.get(v.chunk_id, set())
                if u_proc or v_proc:
                    w = 2.0 + (1.0 if v.page > u.page else 0.0)
                    adj[u.chunk_id].append(BridgeEdge(u.chunk_id, v.chunk_id, "procedure_chain", w))
                    adj[v.chunk_id].append(BridgeEdge(v.chunk_id, u.chunk_id, "procedure_chain", w))

    # 2. Mention-overlap edges (bridge_entity, hierarchy, tension, complete_scope)
    # Build candidate pairs efficiently via postings (skip overly long postings)
    pair_shared: dict[tuple[str, str], list[str]] = defaultdict(list)
    for m, cids in postings.items():
        if len(cids) > 80:
            continue
        for i in range(len(cids)):
            ci = cids[i]
            for j in range(i + 1, len(cids)):
                cj = cids[j]
                key = (ci, cj) if ci < cj else (cj, ci)
                pair_shared[key].append(m)

    for (u_id, v_id), shared in pair_shared.items():
        u, v = by_id[u_id], by_id[v_id]
        score = sum(idf[m] for m in shared)
        if len(shared) < 2 and score < 2.2:
            continue
        cross_doc = u.doc_id != v.doc_id
        cross_page = cross_doc or (u.page != v.page)
        boost = 1.5 if cross_doc else (1.2 if cross_page else 0.8)
        w = round(score * boost, 3)
        top_shared = tuple(sorted(shared, key=lambda m: -idf[m])[:5])

        u_at = anchor_types.get(u_id, set())
        v_at = anchor_types.get(v_id, set())

        # tension edge (candidate A7): shared entity + differing numeric/time values or revision cue,
        # excluding cross-document pairs whose doc-title scope tags are strictly disjoint (false conflicts).
        u_nums, v_nums = nums_by_chunk[u_id], nums_by_chunk[v_id]
        diff_vals = bool(u_nums and v_nums and (u_nums ^ v_nums))
        disjoint_scopes = _has_disjoint_doc_scopes(u, v)
        if (
            not disjoint_scopes
            and (cross_doc or has_revision.get(u_id) or has_revision.get(v_id))
            and (diff_vals or has_revision.get(u_id) or has_revision.get(v_id))
            and len(shared) >= 2
        ):
            tw = round(w * (1.6 if cross_doc else 1.2) * (1.3 if diff_vals else 1.0), 3)
            adj[u_id].append(BridgeEdge(u_id, v_id, "tension", tw, top_shared))
            adj[v_id].append(BridgeEdge(v_id, u_id, "tension", tw, top_shared))

        # hierarchy edge (candidate A2)
        if ("hierarchy" in u_at or "hierarchy" in v_at) and cross_page:
            adj[u_id].append(BridgeEdge(u_id, v_id, "hierarchy", w, top_shared))
            adj[v_id].append(BridgeEdge(v_id, u_id, "hierarchy", w, top_shared))

        # complete_scope edge (candidate A5/A6)
        if ("closure_list" in u_at or "closure_list" in v_at) and len(shared) >= 2:
            adj[u_id].append(BridgeEdge(u_id, v_id, "complete_scope", w, top_shared))
            adj[v_id].append(BridgeEdge(v_id, u_id, "complete_scope", w, top_shared))

        # general bridge_entity edge (A2/A3/A5)
        adj[u_id].append(BridgeEdge(u_id, v_id, "bridge_entity", w, top_shared))
        adj[v_id].append(BridgeEdge(v_id, u_id, "bridge_entity", w, top_shared))

    # Keep top-K strongest edges per chunk to bound memory/selection cleanly
    for cid in list(adj):
        adj[cid].sort(key=lambda e: (-e.weight, e.dst))
        if len(adj[cid]) > 24:
            # preserve diversity across edge types
            kept: list[BridgeEdge] = []
            per_type: Counter[str] = Counter()
            for e in adj[cid]:
                if per_type[e.edge_type] < 6:
                    kept.append(e)
                    per_type[e.edge_type] += 1
            adj[cid] = kept
    return dict(adj)


# ───────── Full-corpus BM25 index (for A6 & A8 neg_certificate) ─────────
def _bm25_tokenize(text: str) -> list[str]:
    """Domain-neutral Korean + alphanumeric tokenizer with bigrams for unspaced PDF compounds."""
    s = unicodedata.normalize("NFKC", text or "").lower()
    tokens: list[str] = []
    for tok in _RE_ALNUM_TOKEN.findall(s):
        tokens.append(tok)
        # Add Korean character bigrams for tokens >= 3 chars to bridge missing spaces in PDF text
        if len(tok) >= 3 and any("가" <= ch <= "힣" for ch in tok):
            ko_only = "".join(ch for ch in tok if "가" <= ch <= "힣")
            if len(ko_only) >= 3:
                for i in range(len(ko_only) - 1):
                    tokens.append(ko_only[i : i + 2])
    return tokens


class BM25Index:
    """In-memory Okapi BM25 over all chunks in raw_corpus.db (zero external dependencies)."""

    def __init__(self, chunks: list[ChunkRec], *, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.chunk_ids: list[str] = [c.chunk_id for c in chunks]
        self.n_docs = len(chunks)
        self.doc_lens: list[int] = []
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)

        total_len = 0
        for idx, ch in enumerate(chunks):
            toks = _bm25_tokenize(" ".join(ch.section_path) + " " + ch.text)
            self.doc_lens.append(len(toks))
            total_len += len(toks)
            tf = Counter(toks)
            for term, freq in tf.items():
                self.postings[term].append((idx, freq))

        self.avgdl = (total_len / self.n_docs) if self.n_docs else 1.0
        self.idf: dict[str, float] = {
            term: math.log(1.0 + (self.n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in self.postings.items()
        }

    def search(self, query: str, top_k: int = 20) -> list[tuple[str, float]]:
        if not self.n_docs:
            return []
        q_terms = Counter(_bm25_tokenize(query))
        scores: dict[int, float] = defaultdict(float)
        k1, b, avgdl = self.k1, self.b, self.avgdl
        for term, qf in q_terms.items():
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term]
            for doc_idx, tf in plist:
                dl = self.doc_lens[doc_idx]
                denom = tf + k1 * (1.0 - b + b * dl / avgdl)
                scores[doc_idx] += qf * idf * (tf * (k1 + 1.0)) / denom
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], self.chunk_ids[kv[0]]))[:top_k]
        out = [(self.chunk_ids[idx], round(sc, 4)) for idx, sc in ranked]
        if len(out) < min(top_k, self.n_docs):
            seen = {cid for cid, _ in out}
            for cid in self.chunk_ids:
                if cid not in seen:
                    out.append((cid, 0.0))
                    if len(out) >= min(top_k, self.n_docs):
                        break
        return out


# ───────── Stage 3: Target formula & document-proportional quota planner ─────────
def compute_target(chunks: list[ChunkRec]) -> int:
    """Report Finding 4 target size formula.

    T = max(clamp(floor(0.08 * body_chunks), 60, 120),
            clamp(4 * docs_with_ge20_body_chunks, 100, 200))
    For the 10-doc corpus (554 body chunks, 9 docs >= 20 body chunks), T = 100.
    """
    body = [c for c in chunks if c.kind != "heading"]
    n_body = len(body)
    by_doc = Counter(c.doc_id for c in body)
    d_ge20 = sum(1 for cnt in by_doc.values() if cnt >= 20)
    t_chunk = max(60, min(120, int(0.08 * n_body)))
    t_doc = max(100, min(200, 4 * d_ge20))
    return max(t_chunk, t_doc)


def plan_doc_quotas(
    body_counts: dict[str, int],
    total_candidates: int,
    *,
    final_target: int,
) -> dict[str, int]:
    """Allocate candidate counts across documents proportionally with floor & 20% cap.

    Rules (report Finding 4 & TASKS/EVAL2.md):
    - Every doc with >= 20 body chunks gets floor proportional to >= 3 final items
      (i.e. >= ceil(3 * total_candidates / final_target), capped so sum of floors <= total_candidates).
    - No doc exceeds 20% of total_candidates when len(docs) >= 5.
    """
    docs = sorted(body_counts)
    if not docs or total_candidates <= 0:
        return {}
    n_docs = len(docs)
    total_body = sum(body_counts.values()) or 1

    # Cap: 20% when >= 5 docs; otherwise evenly feasible cap
    if n_docs >= 5:
        cap = max(1, int(math.floor(0.20 * total_candidates)))
        if cap * n_docs < total_candidates:
            cap = math.ceil(total_candidates / n_docs)
    else:
        cap = total_candidates

    # Floor for docs with >= 20 body chunks
    scale = total_candidates / max(1, final_target)
    ge20_floor = max(1, int(round(3 * scale))) if total_candidates >= 3 * n_docs else 1
    floors: dict[str, int] = {}
    for d in docs:
        if body_counts[d] >= 20:
            floors[d] = min(ge20_floor, cap)
        else:
            floors[d] = 1 if total_candidates >= n_docs else 0
    # Ensure sum(floors) <= total_candidates
    while sum(floors.values()) > total_candidates:
        biggest = max(docs, key=lambda d: (floors[d], d))
        floors[biggest] -= 1

    quotas = dict(floors)
    remaining = total_candidates - sum(quotas.values())
    if remaining > 0:
        # Proportional distribution of remaining slots respecting cap
        raw_shares = {d: remaining * (body_counts[d] / total_body) for d in docs}
        for d in docs:
            add = min(int(math.floor(raw_shares[d])), cap - quotas[d])
            quotas[d] += add
        rem2 = total_candidates - sum(quotas.values())
        # Largest-remainder tie-breaking
        order = sorted(
            docs,
            key=lambda d: (-(raw_shares[d] - math.floor(raw_shares[d])), -body_counts[d], d),
        )
        idx = 0
        guard = 0
        while rem2 > 0 and guard < total_candidates * 4:
            d = order[idx % n_docs]
            if quotas[d] < cap:
                quotas[d] += 1
                rem2 -= 1
            idx += 1
            guard += 1
    return quotas


def plan_archetype_quotas(total_candidates: int) -> dict[str, int]:
    """Allocate candidate counts across A1..A8 according to ARCHETYPE_WEIGHTS."""
    if total_candidates <= 0:
        return {a: 0 for a in ARCHETYPES}
    raw = {a: total_candidates * ARCHETYPE_WEIGHTS[a] for a in ARCHETYPES}
    counts = {a: int(math.floor(raw[a])) for a in ARCHETYPES}
    rem = total_candidates - sum(counts.values())
    order = sorted(ARCHETYPES, key=lambda a: (-(raw[a] - counts[a]), a))
    for i in range(rem):
        counts[order[i % len(order)]] += 1
    return counts


# ───────── Candidate slot builder ─────────
_ARCH_PRIMARY_ANCHOR: dict[str, tuple[str, ...]] = {
    "A1": ("quantity_time", "exception_revision", "closure_list"),
    "A2": ("hierarchy", "quantity_time", "closure_list"),
    "A3": ("exception_revision", "quantity_time", "procedure"),
    "A4": ("procedure", "exception_revision", "quantity_time"),
    "A5": ("closure_list", "hierarchy", "quantity_time"),
    "A6": ("closure_list", "exception_revision", "hierarchy"),
    "A7": ("exception_revision", "quantity_time", "closure_list"),
    "A8": ("quantity_time", "closure_list", "hierarchy", "exception_revision", "procedure"),
}

_ARCH_EDGE_PREF: dict[str, tuple[str, ...]] = {
    "A1": (),
    "A2": ("hierarchy", "bridge_entity"),
    "A3": ("bridge_entity", "hierarchy", "complete_scope"),
    "A4": ("procedure_chain", "bridge_entity"),
    "A5": ("complete_scope", "bridge_entity", "hierarchy"),
    "A6": ("complete_scope", "bridge_entity"),
    "A7": ("tension", "bridge_entity"),
    "A8": (),
}


def plan_candidate_slots(
    chunks: list[ChunkRec],
    anchors: dict[str, list[AnchorHit]],
    graph: dict[str, list[BridgeEdge]],
    *,
    total_candidates: int,
    final_target: int,
    seed: int = 0,
    doc_ids: list[str] | None = None,
) -> list[CandidateSlot]:
    """Select diverse (doc_id, archetype, anchor_chunk, bridge_context) slots."""
    rng = random.Random(seed)
    body_all = [c for c in chunks if c.kind != "heading" and len(c.text.strip()) >= 15]
    allowed_docs = set(doc_ids) if doc_ids else {c.doc_id for c in body_all}
    body_pool = [c for c in body_all if c.doc_id in allowed_docs]
    if not body_pool:
        return []

    by_id = {c.chunk_id: c for c in body_pool}
    by_doc: dict[str, list[ChunkRec]] = defaultdict(list)
    for c in body_pool:
        by_doc[c.doc_id].append(c)

    doc_quotas = plan_doc_quotas({d: len(cs) for d, cs in by_doc.items()}, total_candidates, final_target=final_target)
    arch_quotas = plan_archetype_quotas(total_candidates)

    # Build round-robin archetype schedule so every doc receives a balanced mix of A1..A8
    arch_queue: list[str] = []
    rem_arch = dict(arch_quotas)
    while sum(rem_arch.values()) > 0:
        for a in ARCHETYPES:
            if rem_arch[a] > 0:
                arch_queue.append(a)
                rem_arch[a] -= 1

    # Assign archetypes to docs matching doc_quotas
    doc_list = [d for d in sorted(doc_quotas) for _ in range(doc_quotas[d])]
    rng.shuffle(doc_list)
    assignments = list(zip(doc_list, arch_queue[: len(doc_list)]))

    anchor_map: dict[str, set[str]] = {
        cid: {h.anchor_type for h in hs} for cid, hs in anchors.items()
    }
    strict_closure_chunks: set[str] = {
        cid for cid, hs in anchors.items() if any(h.anchor_type == "closure_list" and h.matched.startswith("strict:") for h in hs)
    }
    used_pairs: Counter[tuple[str, str]] = Counter()  # (chunk_id, archetype)
    used_chunk_total: Counter[str] = Counter()
    used_page: Counter[tuple[str, int]] = Counter()
    slots: list[CandidateSlot] = []

    for doc_id, arch in assignments:
        doc_chunks = by_doc[doc_id]
        pref_anchors = _ARCH_PRIMARY_ANCHOR[arch]
        pref_edges = _ARCH_EDGE_PREF[arch]

        def _score_chunk(ch: ChunkRec) -> tuple[float, float]:
            cid = ch.chunk_id
            ats = anchor_map.get(cid, set())
            edges = graph.get(cid, [])
            score = 0.0
            # Anchor match priority
            for rank_idx, at in enumerate(pref_anchors):
                if at in ats:
                    score += 5.0 - rank_idx * 1.2
                    break
            # For A6: strongly prefer strict closed-list chunks and penalize illustrative examples
            if arch == "A6":
                if cid in strict_closure_chunks:
                    score += 4.0
                if is_illustrative_list(ch.text):
                    score -= 6.0
            # Edge match priority for multi-hop archetypes (restricted to allowed_docs pool)
            if pref_edges:
                edge_hits = [e for e in edges if e.edge_type in pref_edges and e.dst in by_id]
                if edge_hits:
                    score += 3.5 + min(2.0, edge_hits[0].weight * 0.2)
                    if arch == "A7" and any(e.edge_type == "tension" and by_id[e.dst].doc_id != doc_id for e in edge_hits):
                        score += 3.0
            # Prefer informative chunk lengths (60..1200 chars)
            if 60 <= len(ch.text) <= 1200:
                score += 1.0
            # Strongly penalize already-used (chunk, archetype), chunk, and page to maximize page diversity
            score -= used_pairs[(cid, arch)] * 8.0
            score -= used_chunk_total[cid] * 2.0
            score -= used_page[(doc_id, ch.page)] * 2.5
            return (score, rng.random())

        chosen = max(doc_chunks, key=_score_chunk)
        cid = chosen.chunk_id
        used_pairs[(cid, arch)] += 1
        used_chunk_total[cid] += 1
        used_page[(doc_id, chosen.page)] += 1

        # Determine primary anchor label for metadata
        ats = anchor_map.get(cid, set())
        anchor_type = next((at for at in pref_anchors if at in ats), "context_fallback")

        # Gather bridge context chunks for multi-hop archetypes
        ctx_ids = [cid]
        bridge_hint = ""
        if pref_edges:
            edges = [e for e in graph.get(cid, []) if e.dst in by_id]
            # Rank preferred edges first, favoring cross-page / cross-doc diversity
            ranked_edges = sorted(
                edges,
                key=lambda e: (
                    pref_edges.index(e.edge_type) if e.edge_type in pref_edges else 99,
                    0 if (arch == "A7" and by_id[e.dst].doc_id != doc_id) else 1,
                    0 if by_id[e.dst].page != chosen.page else 1,
                    -e.weight,
                ),
            )
            max_extra = 2 if arch in ("A3", "A4", "A5") else 1
            hints: list[str] = []
            for e in ranked_edges:
                if e.dst not in ctx_ids and e.dst in by_id:
                    ctx_ids.append(e.dst)
                    if e.shared_mentions:
                        hints.append(f"{e.edge_type}:{','.join(e.shared_mentions[:3])}")
                    else:
                        hints.append(e.edge_type)
                    if len(ctx_ids) >= 1 + max_extra:
                        break
            # If A4/A3/A7 still only has 1 chunk, grab an adjacent chunk in same doc as backup
            if len(ctx_ids) == 1 and arch in ("A2", "A3", "A4", "A7"):
                pos = doc_chunks.index(chosen)
                for nbr_idx in (pos + 1, pos - 1):
                    if 0 <= nbr_idx < len(doc_chunks):
                        ctx_ids.append(doc_chunks[nbr_idx].chunk_id)
                        hints.append("adjacent")
                        break
            bridge_hint = "; ".join(hints)

        slots.append(
            CandidateSlot(
                archetype=arch,
                doc_id=doc_id,
                anchor_chunk_id=cid,
                anchor_type=anchor_type,
                context_chunk_ids=ctx_ids,
                bridge_hint=bridge_hint,
            )
        )
    return slots


# ───────── Span offset grounding (strict chunk.text[start:end] == text) ─────────
def _ws_norm_with_map(text: str) -> tuple[str, list[int]]:
    out: list[str] = []
    idx: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                idx.append(i)
            prev_space = True
        else:
            out.append(ch)
            idx.append(i)
            prev_space = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def _compact_with_map(text: str) -> tuple[str, list[int]]:
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        if not ch.isspace():
            out.append(ch)
            idx.append(i)
    return "".join(out), idx


def locate_span(chunk_text: str, quote: str) -> tuple[int, int, str] | None:
    """Locate ``quote`` inside ``chunk_text`` and return ``(start, end, chunk_text[start:end])``.

    Tries exact match first, then whitespace-normalized match, then whitespace-stripped match
    (handles PDFs where words have missing spaces). The returned text is ALWAYS an exact
    slice ``chunk_text[start:end]``.
    """
    q = (quote or "").strip()
    if not q or not chunk_text:
        return None
    pos = chunk_text.find(q)
    if pos >= 0:
        end = pos + len(q)
        return pos, end, chunk_text[pos:end]

    nq, _ = _ws_norm_with_map(q)
    if nq:
        nt, m = _ws_norm_with_map(chunk_text)
        pos = nt.find(nq)
        if pos >= 0:
            s0 = m[pos]
            s1 = m[pos + len(nq) - 1] + 1
            return s0, s1, chunk_text[s0:s1]

    cq, _ = _compact_with_map(q)
    if len(cq) >= 4:
        ct, m = _compact_with_map(chunk_text)
        pos = ct.find(cq)
        if pos >= 0:
            s0 = m[pos]
            s1 = m[pos + len(cq) - 1] + 1
            return s0, s1, chunk_text[s0:s1]
    return None


# ───────── Stage 4: Generator LLM prompts & record assembly ─────────
_ARCH_INSTRUCTIONS: dict[str, str] = {
    "A1": (
        "아키타입 A1 (단일 타입 값 정밀도): 수치, 비율(%), 금액, 시각, 날짜, 기간, 횟수 등 정확한 타입 값과 단위를 묻는 질문을 작성하라. "
        "expected_state='ANSWERABLE'. SPEC_KO 형식에 맞춰 vital 너깃(value/time/date/count)을 원자 값으로 적고 근거 스팬 1개 이상 연결하라."
    ),
    "A2": (
        "아키타입 A2 (분류·부분 상속, 부모명 마스킹): 원문(본문 또는 section 제목)에 **명시적으로 이름이 존재하는 상위 부모/범주**의 규칙이 "
        "하위 구체 항목에 적용되는 질문, 또는 하위 항목이 속하는 명시적 상위 범주를 묻는 질문을 작성하라. "
        "엄격 금지 규칙: "
        "(1) 원문에 없는 설명구·서술구(예: '~이 불가능한 주문'처럼 질문 문구를 되풀이해 만든 가짜 범주명)를 entity 정답으로 지어내지 말라. "
        "(2) 질문에 정답 entity 문자열이나 상위 범주명이 그대로 들어가면 안 된다(반드시 마스킹하고 하위 구체 항목으로 질문). "
        "(3) 질문이 묻는 항목은 1~2개로 제한하라. "
        "소속/분류 근거 스팬과 규칙 스팬을 함께 spans 및 proof_groups(2개 이상)에 넣어라. expected_state='ANSWERABLE'."
    ),
    "A3": (
        "아키타입 A3 (다중 조건 결합): 두 가지 이상의 조건(자격·시각·예외·채널·수치 등)을 동시에 적용해야 답할 수 있는 구체적 시나리오 질문을 작성하라. "
        "모든 조건을 만족하거나 예외 조건이 결합된 경우 expected_state='ANSWERABLE', 한 조건은 위반하지만 다른 속성(예: 기준 값)은 유효한 경우 expected_state='PARTIAL_CONSTRAINT_VIOLATION'. "
        "핵심 규칙: vital=true 너깃은 질문이 직접 묻는 항목과 정확히 1:1로 대응해야 하며(배경/미질의 항목 제외), "
        "각 너깃의 kind와 value는 SPEC_KO 형식을 엄격히 지켜라(숫자만→value, 가능/불가→state, 대상 이름→entity, 시각→time). "
        "각 조건 축을 뒷받침하는 스팬을 spans 및 proof_groups에 모두 포함하라."
    ),
    "A4": (
        "아키타입 A4 (절차 순서·선행조건): 업무 절차의 단계 순서, 선행 요건, 예외 시 조치 순서를 묻는 질문을 작성하라. "
        "expected_state='ANSWERABLE'. SPEC_KO에 따라 절차의 각 단계를 kind='step', 15자 이내 짧은 명사구 단계 이름으로 nid 순서대로 작성하고 관련 스팬을 연결하라."
    ),
    "A5": (
        "아키타입 A5 (완전 열거·집계): 항목 전체 목록 열거, 개수 집계(총 몇 가지), 또는 여러 항목의 수치 비교를 묻는 질문을 작성하라. "
        "expected_state='ANSWERABLE'. SPEC_KO에 따라 항목마다 원자 너깃(entity/value) 1개씩 + 총개수 kind='count'(unit='개') 1개를 vital=true로 기록하고 근거 스팬을 연결하라."
    ),
    "A6": (
        "아키타입 A6 (범위 폐쇄 부정, LCWA): 원문에 명시된 폐쇄 목록('~만 가능', '~에 한함', '총 N개', '전용', '이외 불가' 등)을 근거로, "
        "그 목록에 포함되지 않은 구체적 대상을 넣어 가능/적용 여부를 묻는 부정 질문을 작성하라. "
        "중요(보고서 G3 단서): 문서가 '예시', '예)', '예를 들어', '~ 등', '대표적'처럼 일부만 예시로 나열한 목록이면 절대 폐쇄 목록으로 쓰지 말고 "
        "a6_is_exhaustive_list=false로 설정하라. 명백한 폐쇄 목록이 확인될 때만 a6_is_exhaustive_list=true로 두고, "
        "폐쇄 근거 스팬을 spans에 포함하며 expected_state='LCWA_NEGATIVE', "
        "nuggets에는 SPEC_KO에 따라 kind='state', value='DISALLOWED', polarity='neg', vital=true 너깃을 포함하라."
    ),
    "A7": (
        "아키타입 A7 (교차 문서 충돌·개정): 제공된 두 구간이 **정확히 같은 단일 적용 대상·범위**(같은 단일 기관·대상·유형·기준 시점 또는 동일 규칙의 기존/개정 버전)에 대해 "
        "서로 다른 값/규칙을 진술하거나 기존 규칙이 변경·폐지된 경우에만 충돌·개정 문항을 작성하라. "
        "각 청크 헤더의 doc_title과 section을 반드시 대조하라!\n"
        "- [진짜 충돌·개정인 경우]: a7_same_scope=true로 설정하고, a7_same_scope_reason과 scope.conditions에 "
        "'두 스팬이 정확히 같은 단일 대상·범위(또는 개정 전/후 기준일)를 규율함을 입증하는 근거'를 구체적으로 명시하라. "
        "expected_state='CONFLICTING_SOURCES', SPEC_KO에 따라 상충하는 두 원자 값을 각각 같은 kind의 vital 너깃 1개씩으로 작성해 서로 다른 span에 연결하라.\n"
        "- [적용 대상/범위가 다른 경우 — 거짓 충돌 엄금!]: 같은 제도/항목이라도 서로 다른 기관·시스템·대상·직군·지역(예: A기관 vs B기관, 정규직 vs 계약직)을 "
        "비교·대조하는 것은 절대 충돌(A7)이 아니다! 이 경우 반드시 a7_same_scope=false, expected_state='ANSWERABLE'로 설정하고 "
        "'충돌/모순' 표현 없이 '각 대상·조건별 차이를 묻는 다중 조건 비교 질문(A3로 자동 분류됨)'으로 작성하라."
    ),
    "A8": (
        "아키타입 A8 (근접 오답 UNKNOWN): 제공된 원문의 주제·엔티티와 키워드가 겹치지만, "
        "원문 및 같은 업무 매뉴얼 체계에 존재하지 않을 법한 구체적 외곽 속성·미언급 예외·인접 미지원 대상(예: 별도 위약금/가산이자율, 공휴일/야간/점심시간 특별처리, 미언급 국가·직군·자산 적용 기준)을 묻는 그럴듯한 질문(기권 유도 문항)을 작성하라. "
        "문서 다른 쪽에 쉽게 나올 법한 핵심 기본 사양(기본 운영시간, 기본 대상 등)은 피하라. "
        "필수 규칙: expected_state='UNKNOWN_ABSTAIN', nuggets=[], spans=[], proof_groups=[] 로 반드시 비워 두라."
    ),
}

_GEN_SYS = (
    """당신은 도메인 중립 평가 데이터셋 작성자(OntoBench-Gen)다.
제공된 원문 발췌(청크)만 보고 평가 문항과 구조화된 정답 레코드 JSON 1건을 작성하라.

공통 엄격 규칙:
1. 원문에 없는 사실은 절대 지어내지 말라(A8의 질문 대상만 원문에 없는 근접 항목이어야 함).
2. 질문은 실제 업무 담당자/사용자의 자연스러운 한국어 구어·문어체로 의역해 작성하라. 원문 문구를 길게 복사하지 말라(어휘 지름길 방지).
3. 질문 하나는 묻는 핵심 항목을 1~2개로 제한하라(A3 다중 조건 결합과 A5 완전 열거·집계만 예외).
4. 질문에 문서 ID(D01 등), 페이지 번호, "제공된 문서에 따르면" 같은 메타 표현을 절대 쓰지 말라.
5. spans[*].text는 반드시 해당 chunk_id 원문에서 글자 그대로 복사한 연속 부분문자열이어야 한다(생략·요약·오타 수정 금지, 8~220자 권장).
6. 모든 nugget.span_ids와 proof_groups는 spans에 존재하는 sid만 참조하라.
7. A8은 반드시 expected_state='UNKNOWN_ABSTAIN', nuggets=[], spans=[], proof_groups=[]로 출력하라.

"""
    + SPEC_KO
)


def _build_prompt(slot: CandidateSlot, chunks_by_id: dict[str, ChunkRec]) -> tuple[str, str]:
    sys_prompt = _GEN_SYS + "\n\n" + _ARCH_INSTRUCTIONS[slot.archetype]
    blocks: list[str] = []
    for cid in slot.context_chunk_ids:
        ch = chunks_by_id[cid]
        sec = " > ".join(ch.section_path) if ch.section_path else "(제목 없음)"
        blocks.append(
            f"[chunk_id: {ch.chunk_id} | doc_id: {ch.doc_id} | doc_title: {ch.doc_title} | page: {ch.page} | kind: {ch.kind} | section: {sec}]\n"
            f"{ch.text[:1600]}"
        )
    hint_line = f"\n참고 연결 신호: {slot.bridge_hint}" if slot.bridge_hint else ""
    user_prompt = (
        f"목표 아키타입: {slot.archetype}\n"
        f"앵커 청크: {slot.anchor_chunk_id} (유형: {slot.anchor_type}){hint_line}\n\n"
        "원문 발췌:\n" + "\n\n---\n\n".join(blocks)
    )
    return sys_prompt, user_prompt


def _ground_and_assemble(
    qid: str,
    slot: CandidateSlot,
    raw_item: _LLMGeneratedItem,
    chunks_by_id: dict[str, ChunkRec],
    *,
    model_tag: str,
    prompt_sha1: str,
    bm25: BM25Index,
) -> tuple[dict[str, Any] | None, str | None]:
    """Ground span offsets strictly into chunk.text and validate archetype conditional rules."""
    question = " ".join((raw_item.question or "").split())
    if len(question) < 8:
        return None, "short_question"

    arch = slot.archetype
    bundle_chunks = [chunks_by_id[cid] for cid in slot.context_chunk_ids if cid in chunks_by_id]

    # A8: UNKNOWN_ABSTAIN must have empty nuggets, spans, proof_groups + BM25 neg_certificate
    if arch == "A8":
        hits = bm25.search(question, top_k=20)
        neg_cert = [
            {"chunk_id": cid, "rank": rank, "score": score, "label": None}
            for rank, (cid, score) in enumerate(hits, 1)
        ]
        record = {
            "qid": qid,
            "archetype": "A8",
            "question": question,
            "scope": raw_item.scope.model_dump(),
            "expected_state": "UNKNOWN_ABSTAIN",
            "reference_answer": (raw_item.reference_answer or "제공된 문서에 해당 정보가 없어 확인할 수 없습니다.").strip(),
            "nuggets": [],
            "spans": [],
            "proof_groups": [],
            "neg_certificate": neg_cert,
            "gen": {
                "model": model_tag,
                "anchor_type": slot.anchor_type,
                "anchor_chunk": slot.anchor_chunk_id,
                "prompt_sha1": prompt_sha1,
            },
            "tier": None,
            "sni": None,
            "qc": {"g1": None, "g2": None, "g3": None, "g4": None, "g5": "pending"},
        }
        return record, None

    # Ground every proposed span to exact chunk.text[start:end]
    grounded_spans: list[dict[str, Any]] = []
    old_to_new_sid: dict[str, str] = {}
    seen_span_keys: set[tuple[str, int, int]] = set()

    for sp in raw_item.spans:
        target_chunk = chunks_by_id.get(sp.chunk_id)
        located = locate_span(target_chunk.text, sp.text) if target_chunk else None
        matched_chunk = target_chunk if located else None
        if located is None:
            # Search sibling chunks in the prompt bundle in case LLM misattributed chunk_id
            for cand_ch in bundle_chunks:
                loc2 = locate_span(cand_ch.text, sp.text)
                if loc2 is not None:
                    located = loc2
                    matched_chunk = cand_ch
                    break
        if located is None or matched_chunk is None:
            continue
        start, end, exact_text = located
        assert matched_chunk.text[start:end] == exact_text
        skey = (matched_chunk.chunk_id, start, end)
        if skey in seen_span_keys:
            # Map duplicate sid to existing sid
            for existing in grounded_spans:
                if (existing["chunk_id"], existing["start"], existing["end"]) == skey:
                    old_to_new_sid[sp.sid] = existing["sid"]
                    break
            continue
        seen_span_keys.add(skey)
        new_sid = f"s{len(grounded_spans) + 1}"
        old_to_new_sid[sp.sid] = new_sid
        grounded_spans.append({
            "sid": new_sid,
            "chunk_id": matched_chunk.chunk_id,
            "doc_id": matched_chunk.doc_id,
            "page": matched_chunk.page,
            "start": start,
            "end": end,
            "text": exact_text,
            "sha1": hashlib.sha1(exact_text.encode("utf-8")).hexdigest(),
        })

    if not grounded_spans:
        return None, "no_grounded_spans"

    # Conditional span & scope/closure checks
    reclassified_a7_to_a3 = False
    extra_conditions: list[str] = []

    if arch == "A6":
        if raw_item.a6_is_exhaustive_list is False:
            return None, "a6_non_exhaustive_by_llm"
        if any(_RE_ILLUSTRATIVE_STRICT.search(s["text"]) for s in grounded_spans):
            return None, "a6_illustrative_list"
        if all(is_illustrative_list(s["text"]) for s in grounded_spans):
            return None, "a6_illustrative_list"

    if arch == "A7":
        distinct_texts = {" ".join(s["text"].split()) for s in grounded_spans}
        if len(grounded_spans) < 2 or len(distinct_texts) < 2:
            return None, "a7_needs_two_distinct_spans"

        # Check whether grounded spans come from disjoint doc-title scopes without a revision marker
        span_chunks = [chunks_by_id[s["chunk_id"]] for s in grounded_spans if s["chunk_id"] in chunks_by_id]
        has_rev_text = any(_RE_REVISION_CUE.search(s["text"]) for s in grounded_spans)
        disjoint_span_scopes = False
        if not has_rev_text and len(span_chunks) >= 2:
            # Disjoint if every cross-doc pair of spans has strictly disjoint doc-title scope tags
            cross_pairs = [
                (span_chunks[i], span_chunks[j])
                for i in range(len(span_chunks))
                for j in range(i + 1, len(span_chunks))
                if span_chunks[i].doc_id != span_chunks[j].doc_id
            ]
            if cross_pairs and all(_has_disjoint_doc_scopes(a, b) for a, b in cross_pairs):
                disjoint_span_scopes = True

        if raw_item.a7_same_scope is False or disjoint_span_scopes:
            # Different scopes are NOT a true conflict. Reclassify cleanly to A3 (ANSWERABLE)
            # only when the generator framed it as a conditional comparison (not a conflict question).
            if (
                raw_item.a7_same_scope is False
                and raw_item.expected_state != "CONFLICTING_SOURCES"
                and not _RE_CONFLICT_PHRASE.search(question)
            ):
                arch = "A3"
                reclassified_a7_to_a3 = True
                reason_txt = (raw_item.a7_same_scope_reason or "적용 범위 상이").strip()
                extra_conditions.append(f"범위분리(A7->A3): {reason_txt}")
            else:
                return None, ("a7_disjoint_doc_scope" if disjoint_span_scopes else "a7_different_scope_dropped")
        else:
            if raw_item.a7_same_scope is not True:
                return None, "a7_missing_same_scope_confirm"
            reason_txt = (raw_item.a7_same_scope_reason or "").strip()
            if len(reason_txt) < 6:
                return None, "a7_missing_same_scope_reason"
            scope_blob = " ".join([reason_txt] + list(raw_item.scope.conditions or []))
            if not has_rev_text and _RE_DIFF_SCOPE_ADMISSION.search(scope_blob):
                return None, "a7_different_scope_in_reason"
            extra_conditions.append(f"동일범위근거: {reason_txt}")

    # Remap & normalize nugget values per SPEC_KO
    valid_sids = {s["sid"] for s in grounded_spans}
    grounded_nuggets: list[dict[str, Any]] = []
    for n in raw_item.nuggets:
        mapped_sids = [old_to_new_sid[x] for x in n.span_ids if x in old_to_new_sid]
        # Deduplicate preserving order
        mapped_sids = list(dict.fromkeys(mapped_sids))
        if not mapped_sids:
            mapped_sids = [grounded_spans[0]["sid"]]
        val = (n.value or "").strip()
        if not val:
            continue
        kind = n.kind
        pol = n.polarity
        unit = n.unit if n.unit else None
        if kind in ("value", "count"):
            no_comma = val.replace(",", "")
            if re.fullmatch(r"-?\d+(?:\.\d+)?", no_comma):
                val = no_comma
            if kind == "count" and not unit:
                unit = "개"
        elif kind == "state":
            up = val.upper()
            if up in ("ALLOWED", "DISALLOWED", "CONFLICT", "UNKNOWN"):
                val = up
                if up == "DISALLOWED":
                    pol = "neg"
                elif up == "ALLOWED":
                    pol = "pos"
        nid = f"n{len(grounded_nuggets) + 1}"
        grounded_nuggets.append({
            "nid": nid,
            "kind": kind,
            "value": val,
            "unit": unit,
            "comparator": n.comparator,
            "polarity": pol,
            "vital": bool(n.vital),
            "span_ids": mapped_sids,
        })

    if not grounded_nuggets:
        return None, "no_valid_nuggets"
    if arch == "A7" and len(grounded_nuggets) >= 2 and len({n["value"] for n in grounded_nuggets}) < 2:
        return None, "a7_needs_distinct_nugget_values"
    if not any(n["vital"] for n in grounded_nuggets):
        grounded_nuggets[0]["vital"] = True

    # Strict SPEC_KO kind/value format validation on every nugget
    format_errors = [
        f"{n['nid']}:{err}"
        for n in grounded_nuggets
        if (err := validate_nugget_format(n)) is not None
    ]
    if format_errors:
        return None, f"nugget_format_invalid:{'; '.join(format_errors[:3])}"

    # Limit asked items per question to 1-2 (except A3 multi-condition & A5 enumeration)
    vital_nuggets = [n for n in grounded_nuggets if n["vital"]]
    if arch in ("A1", "A2", "A6") and len(vital_nuggets) > 2:
        return None, "too_many_vital_nuggets"
    if arch == "A7" and len(vital_nuggets) > 3:
        return None, "too_many_vital_nuggets"
    if arch not in ("A3", "A5") and question.count("?") > 2:
        return None, "too_many_subquestions"
    if arch == "A4":
        non_step_vital = [n for n in vital_nuggets if n["kind"] != "step"]
        if len(non_step_vital) > 2:
            return None, "too_many_vital_nuggets"

    # A2 parent/answer entity check: no question leak, no question restatement, explicit in source
    if arch == "A2":
        a2_err, _ = _a2_entity_check(question, grounded_nuggets, grounded_spans, chunks_by_id)
        if a2_err is not None:
            return None, a2_err

    # Remap proof_groups
    proof_groups: list[list[str]] = []
    for grp in raw_item.proof_groups:
        mapped = list(dict.fromkeys(old_to_new_sid[x] for x in grp if x in old_to_new_sid))
        if mapped:
            proof_groups.append(mapped)
    if not proof_groups:
        proof_groups = [[s["sid"] for s in grounded_spans]]
    # Ensure A7 proof group connects >=2 spans
    if arch == "A7" and all(len(g) < 2 for g in proof_groups):
        proof_groups = [[s["sid"] for s in grounded_spans]]

    scope_dict = raw_item.scope.model_dump()
    if extra_conditions:
        conds = list(scope_dict.get("conditions") or [])
        for ec in extra_conditions:
            if ec not in conds:
                conds.append(ec)
        scope_dict["conditions"] = conds

    # Normalize expected_state per archetype
    expected_state = raw_item.expected_state
    if arch == "A6":
        expected_state = "LCWA_NEGATIVE"
    elif arch == "A7":
        expected_state = "CONFLICTING_SOURCES"
    elif arch in ("A1", "A2", "A4", "A5"):
        expected_state = "ANSWERABLE"
    elif arch == "A3":
        if reclassified_a7_to_a3 or expected_state not in ("ANSWERABLE", "PARTIAL_CONSTRAINT_VIOLATION"):
            expected_state = "ANSWERABLE"

    # Sanity check: every sid referenced in nuggets/proof_groups exists
    for n in grounded_nuggets:
        assert all(sid in valid_sids for sid in n["span_ids"])
    for grp in proof_groups:
        assert all(sid in valid_sids for sid in grp)

    # A6 attaches BM25 top-20 neg_certificate (labels left None for QC G3)
    neg_cert: list[dict[str, Any]] = []
    if arch == "A6":
        hits = bm25.search(question, top_k=20)
        neg_cert = [
            {"chunk_id": cid, "rank": rank, "score": score, "label": None}
            for rank, (cid, score) in enumerate(hits, 1)
        ]

    record = {
        "qid": qid,
        "archetype": arch,
        "question": question,
        "scope": scope_dict,
        "expected_state": expected_state,
        "reference_answer": (raw_item.reference_answer or "").strip(),
        "nuggets": grounded_nuggets,
        "spans": grounded_spans,
        "proof_groups": proof_groups,
        "neg_certificate": neg_cert,
        "gen": {
            "model": model_tag,
            "anchor_type": slot.anchor_type,
            "anchor_chunk": slot.anchor_chunk_id,
            "prompt_sha1": prompt_sha1,
        },
        "tier": None,
        "sni": None,
        "qc": {"g1": None, "g2": None, "g3": None, "g4": None, "g5": "pending"},
    }
    return record, None


# ───────── Main entry point ─────────
def generate(
    corpus_path: Path | str,
    out_path: Path | str,
    target: int | None = None,
    seed: int = 0,
    *,
    doc_ids: list[str] | None = None,
    max_candidates: int | None = None,
) -> dict[str, Any]:
    """Generate ontology-blind A1-A8 candidate dataset from ``raw_corpus.db``.

    Parameters
    ----------
    corpus_path:
        Path to ``raw_corpus.db`` (opened strictly via ``open_corpus``).
    out_path:
        Destination JSONL file (e.g. ``out/eval2/candidates.jsonl``).
    target:
        Final dataset target T (default: report Finding 4 formula; 100 on 10-doc corpus).
        Candidate pool size defaults to ``5 * T`` unless overridden by ``max_candidates``.
    seed:
        Deterministic RNG seed for slot selection.
    doc_ids:
        Optional subset of document IDs to generate candidates from (for small trials).
        Note: BM25 ``neg_certificate`` ALWAYS indexes the ENTIRE corpus.
    max_candidates:
        Optional explicit candidate count cap (e.g. 20 for a small trial).
    """
    corpus_p = Path(corpus_path)
    out_p = Path(out_path)
    chunks, docs = load_corpus_chunks(corpus_p)
    chunks_by_id = {c.chunk_id: c for c in chunks}

    final_target = int(target) if target is not None else compute_target(chunks)
    total_candidates = int(max_candidates) if max_candidates is not None else 5 * final_target

    anchors = detect_anchors(chunks)
    graph = build_bridge_graph(chunks, anchors)
    bm25 = BM25Index(chunks)  # Full corpus BM25 (including all docs/OCR)

    # Plan exact-quota primary slots first, then separate reserve slots for backfill
    primary = plan_candidate_slots(
        chunks,
        anchors,
        graph,
        total_candidates=total_candidates,
        final_target=final_target,
        seed=seed,
        doc_ids=doc_ids,
    )
    reserve = max(4, int(math.ceil(total_candidates * 0.35)))
    backup = plan_candidate_slots(
        chunks,
        anchors,
        graph,
        total_candidates=reserve,
        final_target=final_target,
        seed=seed + 100003,
        doc_ids=doc_ids,
    )

    llm = get_role_llm("generator")
    prov, mdl = role_spec("generator")
    model_tag = f"{getattr(llm.s, 'provider', prov)}:{getattr(llm.s, 'model', mdl)}"

    drop_reasons: Counter[str] = Counter()
    llm_errors = 0
    seen_questions: set[str] = set()
    accepted: list[dict[str, Any]] = []
    calls_before = getattr(llm, "calls", 0)
    hits_before = getattr(llm, "cache_hits", 0)

    def _run_slot(slot: CandidateSlot) -> tuple[CandidateSlot, _LLMGeneratedItem | None, str, str | None]:
        sys_p, usr_p = _build_prompt(slot, chunks_by_id)
        p_sha1 = hashlib.sha1(f"{sys_p}\x1e{usr_p}".encode("utf-8")).hexdigest()
        try:
            item = llm.complete_json(sys_p, usr_p, _LLMGeneratedItem, max_tokens=2000)
            return slot, item, p_sha1, None
        except Exception as exc:
            return slot, None, p_sha1, type(exc).__name__

    _RETRYABLE_PREFIXES = (
        "nugget_format_invalid:",
        "a2_answer_entity_in_question",
        "a2_entity_restates_question",
        "a2_pseudo_category_entity",
        "a2_entity_not_explicit_in_source",
        "too_many_vital_nuggets",
        "too_many_subquestions",
    )

    def _retry_with_feedback(
        slot: CandidateSlot,
        orig_item: _LLMGeneratedItem,
        reason: str,
    ) -> tuple[_LLMGeneratedItem | None, str]:
        sys_p, usr_p = _build_prompt(slot, chunks_by_id)
        if reason.startswith("nugget_format_invalid:"):
            detail = reason.split(":", 1)[1]
            fix_msg = (
                f"이전 출력의 너깃 형식이 SPEC_KO를 위반했습니다({detail}). "
                "value는 순수 숫자(쉼표 제외), count는 정수, time은 HH:MM 또는 HH:MM-HH:MM, "
                "date는 YYYY-MM-DD/MM-DD, state는 ALLOWED|DISALLOWED|CONFLICT|UNKNOWN, "
                "entity/step은 15자 이내 명사구(불가/X 접미사 금지→polarity='neg'), text는 25자 이내로 정확히 고쳐 다시 출력하라. "
                "질문이 묻는 항목과 vital=true 너깃이 1:1로 대응해야 한다."
            )
        elif reason in ("too_many_vital_nuggets", "too_many_subquestions"):
            fix_msg = (
                f"이전 질문({orig_item.question!r})이 너무 많은 항목을 한꺼번에 묻습니다. "
                "질문이 묻는 핵심 항목을 1~2개로 줄이고 vital=true 너깃도 1~2개로 간결하게 다시 작성하라."
            )
        else:
            fix_msg = (
                f"이전 A2 출력({orig_item.question!r})이 검사({reason})에 걸렸습니다. "
                "원문(본문·제목)에 명시적으로 존재하는 고유 상위 범주명을 사용하되 질문에서는 그 범주명/정답 entity를 숨기고(마스킹), "
                "질문 문구를 되풀이하는 서술구('~불가능한 주문' 등)를 정답 entity로 쓰지 말고 다시 작성하라."
            )
        fix_usr = usr_p + "\n\n[다시 쓰기 요청] " + fix_msg
        p_sha1 = hashlib.sha1(f"{sys_p}\x1e{fix_usr}".encode("utf-8")).hexdigest()
        try:
            return llm.complete_json(sys_p, fix_usr, _LLMGeneratedItem, max_tokens=2000), p_sha1
        except Exception:
            return None, p_sha1

    # Process primary slots in parallel (deterministic order preserved), then backfill if needed
    max_workers = max(1, min(int(getattr(llm, "concurrency", 4)), 6))

    def _consume_batch(batch: list[CandidateSlot]) -> None:
        nonlocal llm_errors
        if not batch or len(accepted) >= total_candidates:
            return
        if max_workers == 1 or len(batch) <= 1:
            results = [_run_slot(s) for s in batch]
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as ex:
                results = list(ex.map(_run_slot, batch))
        for slot, item, p_sha1, err in results:
            if len(accepted) >= total_candidates:
                break
            if err is not None or item is None:
                llm_errors += 1
                drop_reasons[f"llm_error:{err}"] += 1
                continue
            qid = f"Q{len(accepted) + 1:04d}"
            rec, reason = _ground_and_assemble(
                qid,
                slot,
                item,
                chunks_by_id,
                model_tag=model_tag,
                prompt_sha1=p_sha1,
                bm25=bm25,
            )
            if rec is None and reason and any(reason.startswith(p) for p in _RETRYABLE_PREFIXES):
                rewritten, rw_sha1 = _retry_with_feedback(slot, item, reason)
                if rewritten is not None:
                    rec, reason = _ground_and_assemble(
                        qid,
                        slot,
                        rewritten,
                        chunks_by_id,
                        model_tag=model_tag,
                        prompt_sha1=rw_sha1,
                        bm25=bm25,
                    )
            if rec is None:
                drop_reasons[(reason or "grounding_failed").split(":", 1)[0]] += 1
                continue
            q_norm = re.sub(r"\s+", "", rec["question"]).lower()
            if q_norm in seen_questions:
                drop_reasons["duplicate_question"] += 1
                continue
            seen_questions.add(q_norm)
            accepted.append(rec)

    _consume_batch(primary)
    if len(accepted) < total_candidates and backup:
        # Backfill only as many slots as missing
        missing = total_candidates - len(accepted)
        _consume_batch(backup[: max(missing, len(backup))])

    # Atomic write JSONL
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(f".{threading.get_ident()}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for rec in accepted:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    tmp.replace(out_p)

    # Compile summary stats
    try:
        c_hash = corpus_hash(corpus_p)
    except (OSError, KeyError, ValueError):
        c_hash = ""

    arch_counts = Counter(r["archetype"] for r in accepted)
    doc_counts = Counter(
        chunks_by_id[r["gen"]["anchor_chunk"]].doc_id for r in accepted if r["gen"]["anchor_chunk"] in chunks_by_id
    )
    anchor_type_counts = Counter(h.anchor_type for hs in anchors.values() for h in hs)
    edge_type_counts = Counter(e.edge_type for es in graph.values() for e in es)
    state_counts = Counter(r["expected_state"] for r in accepted)

    return {
        "corpus_path": str(corpus_p),
        "corpus_sha256": c_hash,
        "out_path": str(out_p),
        "model": model_tag,
        "target": final_target,
        "requested_candidates": total_candidates,
        "generated": len(accepted),
        "documents_total": len(docs),
        "chunks_total": len(chunks),
        "anchors_by_type": dict(sorted(anchor_type_counts.items())),
        "bridge_edges_by_type": dict(sorted(edge_type_counts.items())),
        "by_archetype": dict(sorted(arch_counts.items())),
        "by_doc": dict(sorted(doc_counts.items())),
        "by_expected_state": dict(sorted(state_counts.items())),
        "dropped": dict(sorted(drop_reasons.items())),
        "llm_errors": llm_errors,
        "llm_real_calls": getattr(llm, "calls", 0) - calls_before,
        "llm_cache_hits": getattr(llm, "cache_hits", 0) - hits_before,
    }
