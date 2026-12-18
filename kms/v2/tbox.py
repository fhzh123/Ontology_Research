"""Corpus-driven TBox induction over the domain-neutral upper ontology. Owner: Engineer_7.

Workflow (CQ-driven middle-out + human approval gate):
1. Check ``<out_dir>/tbox_approved.json`` first. If present and valid, load it directly
   (``approval="APPROVED"``) without calling the LLM.
2. Otherwise, sample document titles + representative chunks and make ONE LLM call to
   propose domain subclasses/properties under ``kms.v2.upper``, together with a short
   ``domain_hint`` and ~10 Competency Questions (CQs).
3. Validate the proposal (CamelCase/camelCase naming, cycle-free hierarchy rooted in
   upper classes, OntoClean rigidity, valid domain/range, ``<= 60`` total classes).
4. Write the validated proposal to ``<out_dir>/tbox_proposal.json`` and return it with
   ``approval="AUTO"`` (recorded to stdout and ``pipeline_run`` for build logs and viz).
5. When offline, corpus is empty, or LLM/parsing fails, fall back cleanly to the fixed
   upper ontology alone (``approval="FALLBACK"``).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from kms.config import REPO_ROOT
from kms.llm import OfflineCacheMiss, get_llm
from kms.models import OntoClass, OntoProperty, TBox
from kms.v2.upper import (
    ROOT_CLASS_ID,
    UPPER_CATEGORY_IDS,
    UPPER_CLASS_IDS,
    UPPER_PROPERTY_IDS,
    upper_tbox,
)

MAX_CLASSES = 60
PROPOSAL_FILENAME = "tbox_proposal.json"
APPROVED_FILENAME = "tbox_approved.json"

_CAMEL = re.compile(r"^[A-Z][A-Za-z0-9]+$")
_LCAMEL = re.compile(r"^[a-z][A-Za-z0-9]+$")
_XSD = frozenset({
    "xsd:string",
    "xsd:decimal",
    "xsd:integer",
    "xsd:time",
    "xsd:date",
    "xsd:boolean",
    "xsd:duration",
})


class TBoxProposal(BaseModel):
    """LLM (or human-edited) proposal for domain classes/properties on top of upper ontology."""

    domain_hint: str = ""
    competency_questions: list[str] = Field(default_factory=list)
    classes: list[OntoClass] = Field(default_factory=list)
    properties: list[OntoProperty] = Field(default_factory=list)
    rationale: str = ""


_SYS = """당신은 도메인 중립 온톨로지 엔지니어다.
주어진 문서 제목·요약 샘플과 고정된 상위 온톨로지(13개 클래스, 18개 속성)를 분석해,
이 코퍼스에 특화된 도메인 TBox를 **추가 제안**하라(기존 상위 class_id/prop_id 재정의 금지).

출력 요구사항:
1. domain_hint: 코퍼스의 업무 도메인을 짧은 한국어 구로 요약하라 (예: "증권 매매 업무", "인사·휴가 규정", "경비 정산 지침").
2. competency_questions: 이 코퍼스로 반드시 답해야 할 핵심 역량질문(CQ) 10개를 작성하라(수치·기간·시각·자격조건·예외·절차·허용범위 질의를 고르게 포함).
3. classes: 위 역량질문에 답하기 위해 상위 온톨로지에 추가할 도메인 하위 클래스만 제안하라.
4. properties: 상위 속성만으로 표현하기 부족한 도메인 특화 속성만 추가 제안하라.

엄격한 모델링 규칙 (OntoClean & OOPS!):
- 모든 제안 클래스의 parent_id는 반드시 Concept 아래의 12개 상위 클래스(Agent, Policy, Procedure, ProcedureStep, Condition, Quantity, Schedule, Object, Document, Channel, Location, Term) 또는 함께 제안한 다른 도메인 클래스여야 한다. 순환 상속 금지.
- OntoClean: 본질적 실체는 rigid, 맥락 의존 개념은 non-rigid, 일시적 역할·채널·등급은 anti-rigid. rigid 클래스는 절대 anti-rigid 클래스(Channel 등)의 하위가 될 수 없다.
- 부분-전체 관계는 subClassOf가 아니라 partOf로 모델링한다(is-a만 상속).
- 명명규칙: class_id는 영문 CamelCase(2자 이상), prop_id는 영문 camelCase(2자 이상), label_ko는 한국어.
- 모든 클래스와 속성에 구체적인 한국어 definition을 작성하고 origin은 'induced'로 설정한다.
- 전체 클래스 수(상위 13개 포함)는 60개 이하여야 한다(권장 도메인 클래스 10~35개). 문서에 근거 없는 클래스는 제안하지 않는다.
- object 속성의 domain/range는 존재하는 클래스여야 하고, datatype 속성의 range는 xsd:string, xsd:decimal, xsd:integer, xsd:time, xsd:date, xsd:boolean, xsd:duration 중 하나여야 한다. 단일 값(수치·시각·비율 등) 속성은 functional=true."""


# ───────── validation & merge ─────────
def _has_anti_rigid_ancestor(parent_id: str | None, classes: dict[str, OntoClass]) -> bool:
    seen: set[str] = set()
    cur = parent_id
    while cur and cur not in seen:
        seen.add(cur)
        node = classes.get(cur)
        if node is None:
            return False
        if node.rigidity == "anti-rigid":
            return True
        cur = node.parent_id
    return False


def merge_proposal(
    base: TBox,
    prop: TBoxProposal,
    *,
    max_classes: int = MAX_CLASSES,
) -> tuple[TBox, list[str]]:
    """Validate and merge a domain proposal onto ``base``.

    Enforces naming conventions, non-empty labels/definitions, cycle-free inheritance
    rooted in ``base``, OntoClean rigidity (no rigid under anti-rigid ancestor),
    ``max_classes`` cap (keeping shallower classes first), and valid property
    domain/range references. Returns ``(merged_tbox, rejection_notes)``.
    """
    notes: list[str] = []
    classes: dict[str, OntoClass] = {c.class_id: c.model_copy() for c in base.classes}
    labels: set[str] = {c.label_ko for c in base.classes}
    props: dict[str, OntoProperty] = {p.prop_id: p.model_copy() for p in base.properties}
    plabels: set[str] = {p.label_ko for p in base.properties}

    # Step 1: syntax & uniqueness pre-filter for proposed classes
    candidates: dict[str, OntoClass] = {}
    cand_labels: set[str] = set()
    for c in prop.classes:
        cid = (c.class_id or "").strip()
        lko = (c.label_ko or "").strip()
        defn = (c.definition or "").strip()
        pid = (c.parent_id or "").strip() if c.parent_id else ""
        if cid in classes or cid in candidates:
            notes.append(f"dup class {cid}")
            continue
        if not lko or lko in labels or lko in cand_labels:
            notes.append(f"dup or empty class label {cid}:{lko}")
            continue
        if not _CAMEL.match(cid):
            notes.append(f"bad class name {cid}")
            continue
        if not defn:
            notes.append(f"class {cid}: missing definition")
            continue
        if not pid:
            notes.append(f"class {cid}: missing parent_id")
            continue
        if pid == cid:
            notes.append(f"class {cid}: inheritance cycle")
            continue
        candidates[cid] = c.model_copy(
            update={"class_id": cid, "label_ko": lko, "parent_id": pid, "definition": defn, "origin": "induced"}
        )
        cand_labels.add(lko)

    # Step 2: cycle detection & depth computation against base classes
    depths: dict[str, int] = {}
    for cid in sorted(candidates):
        seen: set[str] = {cid}
        cur: str | None = candidates[cid].parent_id
        depth = 1
        while cur is not None:
            if cur in classes:
                depths[cid] = depth
                break
            if cur in seen:
                notes.append(f"class {cid}: inheritance cycle")
                break
            if cur not in candidates:
                notes.append(f"class {cid}: unknown parent {cur}")
                break
            seen.add(cur)
            cur = candidates[cur].parent_id
            depth += 1

    # Step 3: insert in breadth-first (depth, class_id) order so parents precede children
    # and class cap trims deeper leaves before higher-level domain classes.
    for cid in sorted(depths, key=lambda k: (depths[k], k)):
        c = candidates[cid]
        if c.parent_id not in classes:
            notes.append(f"class {cid}: parent {c.parent_id} rejected")
            continue
        if c.rigidity == "rigid" and _has_anti_rigid_ancestor(c.parent_id, classes):
            notes.append(f"class {cid}: OntoClean violation (rigid under anti-rigid)")
            continue
        if len(classes) >= max_classes:
            notes.append(f"class {cid}: exceeds max_classes ({max_classes})")
            continue
        classes[cid] = c
        labels.add(c.label_ko)

    # Step 4: validate and merge properties
    for p in sorted(prop.properties, key=lambda x: x.prop_id):
        pid = (p.prop_id or "").strip()
        lko = (p.label_ko or "").strip()
        defn = (p.definition or "").strip()
        dom = (p.domain or "").strip() if p.domain else ""
        rng = (p.range or "").strip()
        if pid in props:
            notes.append(f"dup prop {pid}")
            continue
        if not lko or lko in plabels:
            notes.append(f"dup or empty prop label {pid}:{lko}")
            continue
        if not _LCAMEL.match(pid):
            notes.append(f"bad prop name {pid}")
            continue
        if not defn:
            notes.append(f"prop {pid}: missing definition")
            continue
        if not dom or dom not in classes:
            notes.append(f"prop {pid}: unknown domain {dom!r}")
            continue
        if p.kind == "object" and rng not in classes:
            notes.append(f"prop {pid}: unknown object range {rng!r}")
            continue
        if p.kind == "datatype" and rng not in _XSD:
            notes.append(f"prop {pid}: invalid datatype range {rng!r}")
            continue
        props[pid] = p.model_copy(
            update={"prop_id": pid, "label_ko": lko, "domain": dom, "range": rng, "definition": defn, "origin": "induced"}
        )
        plabels.add(lko)

    cqs = [q.strip() for q in prop.competency_questions if isinstance(q, str) and q.strip()]
    merged = TBox(
        classes=list(classes.values()),
        properties=list(props.values()),
        domain_hint=(prop.domain_hint or "").strip(),
        competency_questions=cqs,
    )
    return merged, notes


def validate_tbox(tbox: TBox, *, max_classes: int = MAX_CLASSES) -> list[str]:
    """Validate a complete TBox. Returns list of error messages (empty list == valid)."""
    errors: list[str] = []
    if len(tbox.classes) > max_classes:
        errors.append(f"class count {len(tbox.classes)} exceeds max_classes ({max_classes})")

    classes: dict[str, OntoClass] = {}
    for c in tbox.classes:
        if c.class_id in classes:
            errors.append(f"duplicate class_id {c.class_id}")
        if not _CAMEL.match(c.class_id):
            errors.append(f"bad class name {c.class_id}")
        if not (c.label_ko or "").strip() or not (c.definition or "").strip():
            errors.append(f"class {c.class_id}: missing label_ko or definition")
        classes[c.class_id] = c

    for c in tbox.classes:
        if c.class_id == ROOT_CLASS_ID:
            if c.parent_id is not None:
                errors.append(f"root class {ROOT_CLASS_ID} must have parent_id=None")
            continue
        if not c.parent_id or c.parent_id not in classes:
            errors.append(f"class {c.class_id}: unknown parent {c.parent_id!r}")
            continue
        seen: set[str] = {c.class_id}
        cur: str | None = c.parent_id
        reached_root = False
        while cur is not None:
            if cur in seen:
                errors.append(f"class {c.class_id}: inheritance cycle")
                break
            if cur not in classes:
                errors.append(f"class {c.class_id}: broken ancestor {cur!r}")
                break
            seen.add(cur)
            if cur == ROOT_CLASS_ID:
                reached_root = True
                break
            cur = classes[cur].parent_id
        if not reached_root and not any(f"class {c.class_id}:" in e for e in errors):
            errors.append(f"class {c.class_id}: not rooted at {ROOT_CLASS_ID}")
        if c.rigidity == "rigid" and _has_anti_rigid_ancestor(c.parent_id, classes):
            errors.append(f"class {c.class_id}: OntoClean violation (rigid under anti-rigid)")

    props: set[str] = set()
    for p in tbox.properties:
        if p.prop_id in props:
            errors.append(f"duplicate prop_id {p.prop_id}")
        props.add(p.prop_id)
        if not _LCAMEL.match(p.prop_id):
            errors.append(f"bad prop name {p.prop_id}")
        if not (p.label_ko or "").strip() or not (p.definition or "").strip():
            errors.append(f"prop {p.prop_id}: missing label_ko or definition")
        if not p.domain or p.domain not in classes:
            errors.append(f"prop {p.prop_id}: unknown domain {p.domain!r}")
        if p.kind == "object" and p.range not in classes:
            errors.append(f"prop {p.prop_id}: unknown object range {p.range!r}")
        if p.kind == "datatype" and p.range not in _XSD:
            errors.append(f"prop {p.prop_id}: invalid datatype range {p.range!r}")
    return errors


# ───────── corpus sampling ─────────
def _doc_summaries(conn: sqlite3.Connection, per_doc: int = 6, width: int = 300, max_chars: int = 18000) -> str:
    """Build a compact domain-neutral summary of all documents (titles + headings + body samples)."""
    docs = conn.execute("SELECT doc_id, title, doc_type, topic FROM document ORDER BY doc_id").fetchall()
    if not docs:
        return ""
    sections: list[str] = []
    total = 0
    for row in docs:
        doc_id, title = row[0], row[1]
        doc_type = row[2] or ""
        topic = row[3] or ""
        header_meta = " · ".join(x for x in (doc_type, topic) if x)
        header = f"## {doc_id} {title}" + (f" ({header_meta})" if header_meta else "")

        headings = conn.execute(
            "SELECT text FROM chunk WHERE doc_id=? AND kind='heading' ORDER BY page, seq LIMIT 3",
            (doc_id,),
        ).fetchall()
        body = conn.execute(
            "SELECT text FROM chunk WHERE doc_id=? AND kind != 'heading' ORDER BY length(text) DESC, chunk_id LIMIT ?",
            (doc_id, per_doc),
        ).fetchall()

        lines = [header]
        seen_txt: set[str] = set()
        for r in list(headings) + list(body):
            snippet = " ".join((r[0] or "").split())[:width]
            if snippet and snippet not in seen_txt:
                seen_txt.add(snippet)
                lines.append(f"- {snippet}")
        block = "\n".join(lines)
        if total + len(block) > max_chars and sections:
            break
        sections.append(block)
        total += len(block) + 1
    return "\n\n".join(sections)


# ───────── approval artifact I/O ─────────
def _resolve_out_dir(out_dir: Path | str | None) -> Path:
    if out_dir is not None:
        return Path(out_dir)
    env_dir = (os.environ.get("KMS_OUT_DIR") or "").strip()
    if env_dir:
        return Path(env_dir)
    return REPO_ROOT / "out" / "v2"


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _save_proposal(path: Path, tbox: TBox, *, rationale: str, rejection_notes: list[str]) -> None:
    payload = {
        "approval": tbox.approval,
        "domain_hint": tbox.domain_hint,
        "competency_questions": tbox.competency_questions,
        "rationale": rationale,
        "classes": [c.model_dump() for c in tbox.classes],
        "properties": [p.model_dump() for p in tbox.properties],
        "rejection_notes": rejection_notes,
    }
    _write_json_atomic(path, payload)


def _load_approved(path: Path, base: TBox) -> tuple[TBox, list[str]]:
    """Load human-approved TBox JSON (accepts either full TBox or domain-only proposal)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw_classes = [OntoClass.model_validate(c) for c in raw.get("classes", [])]
    raw_props = [OntoProperty.model_validate(p) for p in raw.get("properties", [])]

    # Strip fixed upper entries so base upper ontology invariants stay intact,
    # then validate & merge all human-approved domain additions.
    domain_classes = [c for c in raw_classes if c.class_id not in UPPER_CLASS_IDS]
    domain_props = [p for p in raw_props if p.prop_id not in UPPER_PROPERTY_IDS]
    prop = TBoxProposal(
        domain_hint=str(raw.get("domain_hint", "")),
        competency_questions=list(raw.get("competency_questions", [])),
        classes=domain_classes,
        properties=domain_props,
        rationale=str(raw.get("rationale", "")),
    )
    merged, notes = merge_proposal(base, prop, max_classes=MAX_CLASSES)
    return merged.model_copy(update={"approval": "APPROVED"}), notes


def _log_and_record(conn: sqlite3.Connection, tbox: TBox, meta: dict[str, Any]) -> None:
    upper_n = sum(1 for c in tbox.classes if c.origin == "seed")
    induced_n = len(tbox.classes) - upper_n
    print(
        f"[tbox] approval={tbox.approval} domain={tbox.domain_hint or '(upper-only)'} "
        f"classes={len(tbox.classes)} (upper={upper_n}, induced={induced_n}) "
        f"properties={len(tbox.properties)} cqs={len(tbox.competency_questions)}",
        flush=True,
    )
    try:
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pipeline_run'"
        ).fetchone()
        if not has_tbl:
            return
        stats = {
            "version": "v2",
            "approval": tbox.approval,
            "domain_hint": tbox.domain_hint,
            "classes": len(tbox.classes),
            "upper_classes": upper_n,
            "induced_classes": induced_n,
            "properties": len(tbox.properties),
            "competency_questions": tbox.competency_questions,
            **meta,
        }
        conn.execute(
            "INSERT INTO pipeline_run(stage, started_at, finished_at, status, stats_json) "
            "VALUES ('tbox', datetime('now'), datetime('now'), 'OK', ?)",
            (json.dumps(stats, ensure_ascii=False),),
        )
    except sqlite3.Error:
        pass


# ───────── main entry ─────────
def induce_tbox(conn: sqlite3.Connection, *, out_dir: Path | str | None = None) -> TBox:
    """Induce a domain TBox over the upper ontology with human-approval file support.

    Precedence:
    1. ``<out_dir>/tbox_approved.json`` (human-approved) -> ``approval="APPROVED"``
    2. Single LLM call on corpus summary -> validated & saved to ``<out_dir>/tbox_proposal.json``
       -> ``approval="AUTO"``
    3. Offline / empty corpus / LLM failure -> upper ontology only -> ``approval="FALLBACK"``
    """
    base = upper_tbox()
    target_dir = _resolve_out_dir(out_dir)
    proposal_path = target_dir / PROPOSAL_FILENAME
    approved_path = target_dir / APPROVED_FILENAME

    # 1. Human-approved file takes precedence (0 LLM calls, works offline too)
    if approved_path.exists():
        try:
            approved, notes = _load_approved(approved_path, base)
            _log_and_record(
                conn,
                approved,
                {
                    "approved_path": str(approved_path),
                    "proposal_path": str(proposal_path) if proposal_path.exists() else None,
                    "rejection_notes": notes,
                },
            )
            return approved
        except (OSError, ValueError, ValidationError, TypeError, KeyError, AttributeError) as e:
            fallback = base.model_copy(update={"approval": "FALLBACK"})
            _log_and_record(
                conn,
                fallback,
                {"reason": f"approved_load_failed: {e}", "approved_path": str(approved_path)},
            )
            return fallback

    # 2. Offline or empty corpus -> upper ontology fallback
    llm = get_llm()
    if getattr(llm, "offline", False):
        fallback = base.model_copy(update={"approval": "FALLBACK"})
        _log_and_record(conn, fallback, {"reason": "offline"})
        return fallback

    summary = _doc_summaries(conn)
    if not summary.strip():
        fallback = base.model_copy(update={"approval": "FALLBACK"})
        _log_and_record(conn, fallback, {"reason": "empty_corpus"})
        return fallback

    # 3. Single LLM call to propose domain TBox + domain_hint + 10 CQs
    upper_desc = {
        "root": ROOT_CLASS_ID,
        "categories": sorted(UPPER_CATEGORY_IDS),
        "classes": [(c.class_id, c.label_ko, c.parent_id, c.rigidity, c.definition) for c in base.classes],
        "properties": [(p.prop_id, p.label_ko, p.kind, p.domain, p.range, p.functional) for p in base.properties],
    }
    user = (
        "상위 온톨로지 (고정):\n"
        + json.dumps(upper_desc, ensure_ascii=False)
        + "\n\n코퍼스 문서 요약:\n"
        + summary
    )
    try:
        proposal = llm.complete_json(_SYS, user, TBoxProposal)
    except Exception as e:
        fallback = base.model_copy(update={"approval": "FALLBACK"})
        _log_and_record(conn, fallback, {"reason": f"llm_failed: {e}"})
        return fallback

    merged, notes = merge_proposal(base, proposal, max_classes=MAX_CLASSES)
    auto_tbox = merged.model_copy(update={"approval": "AUTO"})
    _save_proposal(proposal_path, auto_tbox, rationale=proposal.rationale, rejection_notes=notes)
    _log_and_record(
        conn,
        auto_tbox,
        {
            "proposal_path": str(proposal_path),
            "approved_path": None,
            "rejection_notes": notes,
        },
    )
    return auto_tbox
