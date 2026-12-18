"""Tests for kms.v2.upper and kms.v2.tbox (E7).

Covers:
- Domain-neutral upper ontology invariants (13 classes, 18 properties, OntoClean, OOPS!, SHACL)
- Corpus-driven TBox induction via fake LLM for BOTH securities trading and HR/leave policy corpora
- Validation rules: naming, definitions, cycles, OntoClean, domain/range, max_classes=60 cap
- Human approval workflow: tbox_proposal.json (approval=AUTO) -> tbox_approved.json (approval=APPROVED)
- Offline / empty-corpus / LLM-failure fallback to upper ontology (approval=FALLBACK)
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import kms.llm
import kms.v2.tbox as v2_tbox
from kms.models import OntoClass, OntoProperty, TBox
from kms.ontology.export import export_ttl
from kms.ontology.quality import quality_report
from kms.store.db import connect, save_tbox
from kms.store.views import build_semantic_views
from kms.v2.tbox import (
    APPROVED_FILENAME,
    MAX_CLASSES,
    PROPOSAL_FILENAME,
    TBoxProposal,
    induce_tbox,
    merge_proposal,
    validate_tbox,
)
from kms.v2.upper import (
    ROOT_CLASS_ID,
    UPPER_CATEGORY_IDS,
    UPPER_CLASS_IDS,
    UPPER_CLASSES,
    UPPER_PROPERTIES,
    UPPER_PROPERTY_IDS,
    is_upper_class,
    upper_ancestor,
    upper_tbox,
)


class FakeLLM:
    """Deterministic fake LLM for testing induce_tbox without network/API calls."""

    def __init__(self, proposal: TBoxProposal | Exception):
        self.proposal = proposal
        self.offline = False
        self.calls = 0
        self.prompts: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str, model, **kwargs):
        self.calls += 1
        self.prompts.append((system, user))
        if isinstance(self.proposal, Exception):
            raise self.proposal
        return model.model_validate(self.proposal.model_dump())


def _make_corpus_db(docs: list[tuple[str, str, str, list[tuple[str, str]]]]) -> sqlite3.Connection:
    """Create an in-memory KMS DB populated with documents and chunks."""
    conn = connect(":memory:")
    for doc_id, title, doc_type, chunks in docs:
        conn.execute(
            "INSERT INTO document(doc_id, title, filename, path, doc_type, topic, sha256, page_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, title, f"{doc_id}_{title}.pdf", f"/tmp/{doc_id}.pdf", doc_type, title, "0" * 64, 1),
        )
        pos = 0
        for seq, (kind, text) in enumerate(chunks, 1):
            conn.execute(
                "INSERT INTO chunk(chunk_id, doc_id, page, seq, kind, section_path, text, char_start, char_end, source) "
                "VALUES (?, ?, 1, ?, ?, '[]', ?, ?, ?, 'text')",
                (f"{doc_id}:p001:{seq:03d}", doc_id, seq, kind, text, pos, pos + len(text)),
            )
            pos += len(text) + 1
    return conn


def _securities_proposal() -> TBoxProposal:
    """Realistic securities-domain proposal (including multi-level out-of-order hierarchy)."""
    return TBoxProposal(
        domain_hint="증권 매매 업무",
        competency_questions=[
            "KRX 정규시장 매매거래시간은 몇 시부터 몇 시까지인가?",
            "NXT 프리마켓과 애프터마켓 운영시간은 어떻게 되는가?",
            "국내주식 온라인 매매 수수료율은 얼마인가?",
            "미국 주식 거래 시 적용되는 양도소득세 기본공제 금액은 얼마인가?",
            "NXT에서 허용되는 주문유형에는 어떤 것들이 있는가?",
            "국내주식 가격제한폭은 기준가 대비 몇 %인가?",
            "해외주식 결제주기(T+N)는 시장별로 어떻게 다른가?",
            "공동인증서 발급 절차는 어떤 단계로 진행되는가?",
            "간편인증을 이용할 수 있는 거래 채널은 무엇인가?",
            "서머타임 적용 시 미국 정규장 거래시간 예외는 무엇인가?",
        ],
        classes=[
            # Deliberately out of alphabetical order: DomesticExchange -> Exchange -> Agent
            OntoClass(
                class_id="DomesticExchange",
                label_ko="국내거래소",
                parent_id="Exchange",
                definition="국내에서 운영되는 증권 거래소 또는 대체거래소(KRX, NXT)",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Exchange",
                label_ko="거래소",
                parent_id="Agent",
                definition="증권 매매체결 기능을 제공하는 거래소 기관",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Market",
                label_ko="시장",
                parent_id="Location",
                definition="증권이 거래되는 국내 또는 해외 시장 권역",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="TradingSession",
                label_ko="매매시간대",
                parent_id="Schedule",
                definition="주문접수·체결이 이루어지는 거래소 장 구분",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="RegularSession",
                label_ko="정규장",
                parent_id="TradingSession",
                definition="거래소의 정규 매매시간대",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Charge",
                label_ko="거래비용",
                parent_id="Quantity",
                definition="수수료·세금 등 거래에 부과되는 금액 또는 비율",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Fee",
                label_ko="수수료",
                parent_id="Charge",
                definition="증권사 또는 거래소가 부과하는 매매 수수료",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Tax",
                label_ko="세금",
                parent_id="Charge",
                definition="증권거래세·양도소득세 등 거래 관련 제세금",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="OrderType",
                label_ko="주문유형",
                parent_id="Object",
                definition="지정가, 시장가, 중간가 등 주문 호가 유형",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="TradingChannel",
                label_ko="거래채널",
                parent_id="Channel",
                definition="HTS, MTS, 영업점 등 주문을 접수하는 채널 역할",
                rigidity="anti-rigid",
            ),
        ],
        properties=[
            OntoProperty(
                prop_id="allowsOrderType",
                label_ko="허용 주문유형",
                kind="object",
                domain="Exchange",
                range="OrderType",
                definition="거래소에서 허용하는 주문유형",
            ),
            OntoProperty(
                prop_id="operatesIn",
                label_ko="운영 시장",
                kind="object",
                domain="Exchange",
                range="Market",
                definition="거래소가 속해 운영하는 시장 권역",
            ),
            OntoProperty(
                prop_id="feeRate",
                label_ko="수수료율(%)",
                kind="datatype",
                domain="Fee",
                range="xsd:decimal",
                functional=True,
                definition="거래 금액 대비 부과되는 수수료 비율(%)",
            ),
        ],
        rationale="증권 매매제도 문서의 거래소·시장·매매시간대·수수료·주문유형 역량질문을 반영함",
    )


def _hr_proposal() -> TBoxProposal:
    """Realistic HR / leave-policy domain proposal (completely non-financial)."""
    return TBoxProposal(
        domain_hint="인사·휴가 규정",
        competency_questions=[
            "근속 1년 이상 직원에게 부여되는 기본 연차 일수는 며칠인가?",
            "근속 1년 미만 신입사원의 월차 발생 기준은 어떻게 되는가?",
            "경조휴가 중 본인 결혼 시 부여되는 휴가 일수와 경조금은 얼마인가?",
            "육아휴직 신청 자격 조건과 최대 사용 기간은 얼마인가?",
            "연차 휴가 신청은 최소 며칠 전까지 완료해야 하는가?",
            "휴가 신청 절차는 어떤 단계와 승인권자를 거치는가?",
            "병가 신청 시 제출해야 하는 필수 증빙서류는 무엇인가?",
            "미사용 연차 수당 지급 예외 조건은 무엇인가?",
            "휴가 신청을 접수할 수 있는 사내 채널은 어디인가?",
            "유연근무제 코어타임 운영시간대는 몇 시부터 몇 시까지인가?",
        ],
        classes=[
            OntoClass(
                class_id="Employee",
                label_ko="직원",
                parent_id="Agent",
                definition="회사에 소속되어 인사·휴가 규정의 적용을 받는 임직원",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="Department",
                label_ko="부서",
                parent_id="Agent",
                definition="직원이 소속된 조직 단위(팀, 본부, 인사팀)",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="LeavePolicy",
                label_ko="휴가규정",
                parent_id="Policy",
                definition="연차, 병가, 경조휴가 등 휴가 부여 및 사용 기준 규정",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="LeaveType",
                label_ko="휴가유형",
                parent_id="Object",
                definition="직원이 사용할 수 있는 휴가의 종류(연차, 경조, 병가 등)",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="AnnualLeave",
                label_ko="연차유급휴가",
                parent_id="LeaveType",
                definition="근속기간에 따라 매년 부여되는 유급 휴가",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="TenureCondition",
                label_ko="근속요건",
                parent_id="Condition",
                definition="휴가·복리후생 적용을 위해 충족해야 하는 근속기간 자격 조건",
                rigidity="non-rigid",
            ),
            OntoClass(
                class_id="LeaveAllowance",
                label_ko="휴가부여일수",
                parent_id="Quantity",
                definition="휴가유형별로 부여되는 정량 일수 또는 한도",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="WorkHours",
                label_ko="근무시간대",
                parent_id="Schedule",
                definition="정규 근무시간 및 유연근무 코어타임 구간",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="LeaveRequestForm",
                label_ko="휴가신청서",
                parent_id="Document",
                definition="휴가 사용 시 제출하는 신청서 및 진단서 등 증빙서류",
                rigidity="rigid",
            ),
            OntoClass(
                class_id="HrPortal",
                label_ko="인사포털",
                parent_id="Channel",
                definition="휴가 신청·결재를 처리하는 사내 그룹웨어/HR 포털 채널",
                rigidity="anti-rigid",
            ),
        ],
        properties=[
            OntoProperty(
                prop_id="belongsToDept",
                label_ko="소속 부서",
                kind="object",
                domain="Employee",
                range="Department",
                definition="직원이 소속된 부서",
            ),
            OntoProperty(
                prop_id="grantsLeave",
                label_ko="부여 휴가유형",
                kind="object",
                domain="LeavePolicy",
                range="LeaveType",
                definition="휴가규정이 부여하는 휴가유형",
            ),
            OntoProperty(
                prop_id="grantedDays",
                label_ko="부여 일수",
                kind="datatype",
                domain="LeaveAllowance",
                range="xsd:integer",
                functional=True,
                definition="부여되는 휴가 일수(일 단위 정수)",
            ),
        ],
        rationale="인사·휴가 규정 코퍼스의 직원·부서·연차·근속조건·신청서식 역량질문을 반영함",
    )


# ───────── 1. Upper ontology tests ─────────
def test_upper_ontology_structure_and_quality(tmp_path):
    tb = upper_tbox()
    assert 10 <= len(tb.classes) <= 14
    assert len(UPPER_CLASSES) == 13
    assert len(UPPER_PROPERTIES) == 18

    # Required E7/E6 classes & properties exist
    required_classes = {
        "Concept", "Agent", "Policy", "Procedure", "ProcedureStep",
        "Condition", "Quantity", "Schedule", "Object", "Document",
        "Channel", "Location", "Term",
    }
    assert required_classes == UPPER_CLASS_IDS
    assert ROOT_CLASS_ID == "Concept"
    assert len(UPPER_CATEGORY_IDS) == 12

    required_props = {
        "partOf", "appliesTo", "hasCondition", "hasStep", "hasQuantity",
        "hasSchedule", "requires", "approvedBy", "availableOn",
        "description", "value", "unit", "startTime", "endTime", "stepOrder",
    }
    assert required_props <= UPPER_PROPERTY_IDS

    # OntoClean & mereology checks
    by_id = {c.class_id: c for c in tb.classes}
    assert by_id["Concept"].parent_id is None
    assert by_id["ProcedureStep"].parent_id == "Concept"  # partOf, not subClassOf Procedure
    assert by_id["ProcedureStep"].rigidity == "non-rigid"
    assert by_id["Condition"].rigidity == "non-rigid"
    assert by_id["Channel"].rigidity == "anti-rigid"
    assert all(c.origin == "seed" for c in tb.classes)
    assert all(p.origin == "seed" for p in tb.properties)

    # Strictly domain-neutral: no securities/finance terms in upper ontology
    serialized = tb.model_dump_json()
    for banned in ("증권", "KRX", "NXT", "거래소", "매매시간", "호가단위", "증거금"):
        assert banned not in serialized

    assert validate_tbox(tb) == []

    # Persists cleanly to SQLite, builds semantic views, exports TTL, passes OOPS! + pySHACL
    conn = connect(":memory:")
    save_tbox(conn, tb)
    views = build_semantic_views(conn)
    assert "v_quantity" in views and "v_schedule" in views and "v_procedure_step" in views
    paths = export_ttl(conn, tmp_path / "onto")
    assert [p.name for p in paths] == ["ontology.ttl", "abox.ttl", "shapes.ttl"]

    rep = quality_report(conn)
    bad_pitfalls = [
        p for p in rep["pitfalls"]
        if p["severity"] in ("critical", "important") and p["count"]
    ]
    assert not bad_pitfalls, bad_pitfalls
    assert rep["shacl"]["conforms"] is True


def test_upper_ancestor_helper():
    merged, notes = merge_proposal(upper_tbox(), _securities_proposal())
    assert notes == []
    assert is_upper_class("Quantity")
    assert not is_upper_class("DomesticExchange")
    assert upper_ancestor("Concept", merged) == "Concept"
    assert upper_ancestor("Schedule", merged) == "Schedule"
    assert upper_ancestor("RegularSession", merged) == "Schedule"
    assert upper_ancestor("DomesticExchange", merged) == "Agent"
    assert upper_ancestor("Fee", merged) == "Quantity"
    assert upper_ancestor("UnknownClass", merged) is None


# ───────── 2. Securities & HR corpus induction tests (Fake LLM) ─────────
def test_induce_securities_corpus_with_fake_llm(monkeypatch, tmp_path):
    conn = _make_corpus_db([
        (
            "D01",
            "KRX 매매제도",
            "교육자료",
            [
                ("heading", "1. 정규시장 매매시간"),
                ("paragraph", "KRX 정규시장 매매시간은 09:00~15:30이며 가격제한폭은 30%입니다."),
                ("table", "| 구분 | 시간 |\n|---|---|\n| 정규장 | 09:00~15:30 |"),
            ],
        ),
        (
            "D02",
            "NXT 매매제도",
            "업무매뉴얼",
            [
                ("heading", "1. 프리마켓 및 애프터마켓"),
                ("paragraph", "NXT 프리마켓은 08:00~08:50, 애프터마켓은 15:30~20:00이며 중간가 주문을 허용합니다."),
            ],
        ),
    ])
    fake = FakeLLM(_securities_proposal())
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake)

    tbox = induce_tbox(conn, out_dir=tmp_path)

    assert fake.calls == 1
    assert tbox.approval == "AUTO"
    assert tbox.domain_hint == "증권 매매 업무"
    assert len(tbox.competency_questions) == 10
    assert validate_tbox(tbox) == []

    ids = {c.class_id for c in tbox.classes}
    assert {"DomesticExchange", "Exchange", "Market", "TradingSession", "RegularSession", "Fee", "Tax", "TradingChannel"} <= ids
    assert UPPER_CLASS_IDS <= ids
    assert len(tbox.classes) == len(UPPER_CLASSES) + 10
    assert {"allowsOrderType", "operatesIn", "feeRate"} <= {p.prop_id for p in tbox.properties}

    # Proposal artifact written to out_dir/tbox_proposal.json
    prop_file = tmp_path / PROPOSAL_FILENAME
    assert prop_file.exists()
    saved = json.loads(prop_file.read_text(encoding="utf-8"))
    assert saved["approval"] == "AUTO"
    assert saved["domain_hint"] == "증권 매매 업무"
    assert len(saved["competency_questions"]) == 10
    assert saved["rejection_notes"] == []

    # Recorded in pipeline_run for viz & build logs
    run_row = conn.execute("SELECT stats_json FROM pipeline_run WHERE stage='tbox'").fetchone()
    assert run_row is not None
    stats = json.loads(run_row["stats_json"])
    assert stats["approval"] == "AUTO"
    assert stats["domain_hint"] == "증권 매매 업무"
    assert stats["upper_classes"] == 13
    assert stats["induced_classes"] == 10

    # End-to-end DB + semantic views + quality gate
    save_tbox(conn, tbox)
    build_semantic_views(conn)
    rep = quality_report(conn)
    assert not [p for p in rep["pitfalls"] if p["severity"] in ("critical", "important") and p["count"]]
    assert rep["shacl"]["conforms"] is True


def test_induce_hr_leave_policy_corpus_with_fake_llm(monkeypatch, tmp_path):
    conn = _make_corpus_db([
        (
            "H01",
            "취업규칙 및 휴가규정",
            "사규",
            [
                ("heading", "제3장 연차유급휴가"),
                ("paragraph", "근속 1년 이상 직원은 연차 15일을 부여한다. 단, 출근율 80% 미만 시 월 1일 부여한다."),
                ("paragraph", "휴가 신청은 사내 HR 포털에서 최소 3일 전에 부서장 승인을 받아야 한다."),
            ],
        ),
        (
            "H02",
            "경조휴가 및 복리후생 지침",
            "지침",
            [
                ("heading", "경조휴가 기준"),
                ("table", "| 사유 | 휴가일수 | 경조금 |\n|---|---|---|\n| 본인 결혼 | 5일 | 100만원 |"),
            ],
        ),
    ])
    fake = FakeLLM(_hr_proposal())
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake)

    tbox = induce_tbox(conn, out_dir=tmp_path)

    assert fake.calls == 1
    assert tbox.approval == "AUTO"
    assert tbox.domain_hint == "인사·휴가 규정"
    assert len(tbox.competency_questions) == 10
    assert validate_tbox(tbox) == []

    ids = {c.class_id for c in tbox.classes}
    assert {"Employee", "Department", "LeavePolicy", "AnnualLeave", "TenureCondition", "LeaveAllowance", "HrPortal"} <= ids
    # Zero financial/securities seed classes leaked
    assert not ({"Exchange", "Market", "OrderType", "TradingSession", "TickSize"} & ids)

    # Every induced HR class cleanly maps to an upper ontology category
    assert upper_ancestor("Employee", tbox) == "Agent"
    assert upper_ancestor("AnnualLeave", tbox) == "Object"
    assert upper_ancestor("LeaveAllowance", tbox) == "Quantity"
    assert upper_ancestor("TenureCondition", tbox) == "Condition"
    assert upper_ancestor("WorkHours", tbox) == "Schedule"
    assert upper_ancestor("LeaveRequestForm", tbox) == "Document"
    assert upper_ancestor("HrPortal", tbox) == "Channel"

    save_tbox(conn, tbox)
    build_semantic_views(conn)
    rep = quality_report(conn)
    assert not [p for p in rep["pitfalls"] if p["severity"] in ("critical", "important") and p["count"]]
    assert rep["shacl"]["conforms"] is True


# ───────── 3. Validation & edge-case tests ─────────
def test_merge_rejects_bad_names_cycles_ontoclean_and_bad_domain_range():
    base = upper_tbox()
    prop = TBoxProposal(
        domain_hint="검증 테스트",
        classes=[
            # Valid multi-level
            OntoClass(class_id="ValidSub", label_ko="유효하위", parent_id="ValidBase", definition="유효한 하위 클래스"),
            OntoClass(class_id="ValidBase", label_ko="유효기본", parent_id="Object", definition="유효한 기본 클래스"),
            # Valid anti-rigid & non-rigid under Channel (anti-rigid)
            OntoClass(class_id="WebChannel", label_ko="웹채널", parent_id="Channel", definition="웹 기반 채널", rigidity="non-rigid"),
            # Invalid: rigid indirectly under anti-rigid Channel via WebChannel (non-rigid)
            OntoClass(class_id="RigidUnderWeb", label_ko="강직웹", parent_id="WebChannel", definition="간접 OntoClean 위반", rigidity="rigid"),
            # Invalid: rigid directly under anti-rigid Channel
            OntoClass(class_id="RigidChannel", label_ko="강직채널", parent_id="Channel", definition="직접 OntoClean 위반", rigidity="rigid"),
            # Invalid: duplicate upper class
            OntoClass(class_id="Agent", label_ko="중복주체", parent_id="Concept", definition="상위 재정의 금지"),
            # Invalid: duplicate Korean label
            OntoClass(class_id="DupLabel", label_ko="유효기본", parent_id="Object", definition="중복 한글 라벨"),
            # Invalid: naming rules
            OntoClass(class_id="bad_snake", label_ko="스네이크", parent_id="Object", definition="잘못된 이름"),
            OntoClass(class_id="lowercase", label_ko="소문자", parent_id="Object", definition="잘못된 이름"),
            OntoClass(class_id="X", label_ko="한글자", parent_id="Object", definition="너무 짧은 이름"),
            # Invalid: missing definition / missing parent
            OntoClass(class_id="NoDef", label_ko="정의누락", parent_id="Object", definition="   "),
            OntoClass(class_id="NoParent", label_ko="부모없음", parent_id=None, definition="루트 추가 금지"),
            # Invalid: self-cycle & 2-node cycle & child of cycle
            OntoClass(class_id="SelfLoop", label_ko="자기순환", parent_id="SelfLoop", definition="자기 참조"),
            OntoClass(class_id="CycleA", label_ko="순환A", parent_id="CycleB", definition="상호 순환 A"),
            OntoClass(class_id="CycleB", label_ko="순환B", parent_id="CycleA", definition="상호 순환 B"),
            OntoClass(class_id="CycleChild", label_ko="순환자식", parent_id="CycleA", definition="순환의 자식"),
            # Invalid: unknown parent
            OntoClass(class_id="GhostChild", label_ko="유령자식", parent_id="DoesNotExist", definition="없는 부모"),
        ],
        properties=[
            # Valid properties
            OntoProperty(prop_id="validObjProp", label_ko="유효객체속성", kind="object", domain="ValidBase", range="ValidSub", definition="유효"),
            OntoProperty(prop_id="validDtProp", label_ko="유효값속성", kind="datatype", domain="ValidSub", range="xsd:integer", definition="유효"),
            # Invalid: duplicate upper property
            OntoProperty(prop_id="partOf", label_ko="중복부분", kind="object", domain="Concept", range="Concept", definition="중복"),
            # Invalid: naming
            OntoProperty(prop_id="BadProp", label_ko="대문자속성", kind="datatype", domain="ValidBase", range="xsd:string", definition="이름오류"),
            OntoProperty(prop_id="bad_prop", label_ko="언더바속성", kind="datatype", domain="ValidBase", range="xsd:string", definition="이름오류"),
            # Invalid: missing definition
            OntoProperty(prop_id="noDefProp", label_ko="정의없음속성", kind="datatype", domain="ValidBase", range="xsd:string", definition=""),
            # Invalid: domain/range referring to rejected/missing classes or bad XSD
            OntoProperty(prop_id="badDomain", label_ko="없는도메인", kind="datatype", domain="CycleA", range="xsd:string", definition="순환 도메인"),
            OntoProperty(prop_id="badObjRange", label_ko="없는레인지", kind="object", domain="ValidBase", range="GhostChild", definition="없는 레인지"),
            OntoProperty(prop_id="badXsd", label_ko="잘못된타입", kind="datatype", domain="ValidBase", range="xsd:float", definition="비허용 XSD"),
        ],
    )

    merged, notes = merge_proposal(base, prop)
    ids = {c.class_id for c in merged.classes}
    pids = {p.prop_id for p in merged.properties}

    assert {"ValidBase", "ValidSub", "WebChannel"} <= ids
    rejected_classes = {
        "RigidUnderWeb", "RigidChannel", "DupLabel", "bad_snake", "lowercase", "X",
        "NoDef", "NoParent", "SelfLoop", "CycleA", "CycleB", "CycleChild", "GhostChild",
    }
    assert not (rejected_classes & ids)

    assert {"validObjProp", "validDtProp"} <= pids
    assert not ({"BadProp", "bad_prop", "noDefProp", "badDomain", "badObjRange", "badXsd"} & pids)
    assert len(notes) >= 20
    assert validate_tbox(merged) == []


def test_merge_enforces_max_classes_cap_and_drops_dangling_props():
    base = upper_tbox()
    # Create 55 depth-1 classes + 10 depth-2 classes (total 13 + 65 = 78 > 60)
    depth1 = [
        OntoClass(
            class_id=f"DomainClass{i:02d}",
            label_ko=f"도메인클래스{i:02d}",
            parent_id="Object",
            definition=f"깊이 1 테스트 클래스 {i}",
        )
        for i in range(55)
    ]
    depth2 = [
        OntoClass(
            class_id=f"DeepLeaf{i:02d}",
            label_ko=f"깊은리프{i:02d}",
            parent_id="DomainClass00",
            definition=f"깊이 2 테스트 클래스 {i}",
        )
        for i in range(10)
    ]
    props = [
        OntoProperty(
            prop_id="propOnKept",
            label_ko="유지속성",
            kind="datatype",
            domain="DomainClass00",
            range="xsd:string",
            definition="유지된 클래스의 속성",
        ),
        OntoProperty(
            prop_id="propOnCapped",
            label_ko="초과속성",
            kind="datatype",
            domain="DeepLeaf00",
            range="xsd:string",
            definition="상한 초과로 잘린 클래스의 속성",
        ),
    ]
    merged, notes = merge_proposal(base, TBoxProposal(classes=depth1 + depth2, properties=props))

    assert len(merged.classes) == MAX_CLASSES == 60
    ids = {c.class_id for c in merged.classes}
    # Shallower classes were prioritized over deeper leaves
    assert "DomainClass00" in ids
    assert "DeepLeaf00" not in ids
    assert any("exceeds max_classes" in n for n in notes)

    pids = {p.prop_id for p in merged.properties}
    assert "propOnKept" in pids
    assert "propOnCapped" not in pids
    assert validate_tbox(merged) == []


# ───────── 4. Human approval gate tests ─────────
def test_human_approval_overrides_proposal_without_llm_call(monkeypatch, tmp_path):
    conn = _make_corpus_db([
        ("H01", "휴가규정", "사규", [("paragraph", "근속 1년 이상 직원은 연차 15일을 부여한다.")]),
    ])
    fake = FakeLLM(_hr_proposal())
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake)

    # First run: AUTO proposal saved to tbox_proposal.json
    auto_tb = induce_tbox(conn, out_dir=tmp_path)
    assert auto_tb.approval == "AUTO"
    assert fake.calls == 1

    # Human reviews tbox_proposal.json, edits it, and saves as tbox_approved.json
    proposal_data = json.loads((tmp_path / PROPOSAL_FILENAME).read_text(encoding="utf-8"))
    proposal_data["domain_hint"] = "사내 인사·복리후생 규정 (승인본)"
    # Remove one induced class (HrPortal) and add a human-curated class (ParentalLeave)
    proposal_data["classes"] = [c for c in proposal_data["classes"] if c["class_id"] != "HrPortal"]
    proposal_data["classes"].append(
        OntoClass(
            class_id="ParentalLeave",
            label_ko="육아휴직",
            parent_id="LeaveType",
            definition="자녀 양육을 위해 법령·사규에 따라 사용하는 휴직",
        ).model_dump()
    )
    (tmp_path / APPROVED_FILENAME).write_text(
        json.dumps(proposal_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Second run: even if LLM would explode, tbox_approved.json is used directly with 0 LLM calls
    failing_llm = FakeLLM(RuntimeError("LLM should not be called when approved file exists"))
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: failing_llm)

    approved_tb = induce_tbox(conn, out_dir=tmp_path)
    assert failing_llm.calls == 0
    assert approved_tb.approval == "APPROVED"
    assert approved_tb.domain_hint == "사내 인사·복리후생 규정 (승인본)"
    ids = {c.class_id for c in approved_tb.classes}
    assert UPPER_CLASS_IDS <= ids
    assert "ParentalLeave" in ids
    assert "HrPortal" not in ids
    assert validate_tbox(approved_tb) == []

    # Latest pipeline_run reflects APPROVED
    row = conn.execute("SELECT stats_json FROM pipeline_run WHERE stage='tbox' ORDER BY run_id DESC LIMIT 1").fetchone()
    assert json.loads(row["stats_json"])["approval"] == "APPROVED"


def test_human_approved_domain_only_format_and_corrupt_fallback(monkeypatch, tmp_path):
    conn = _make_corpus_db([("H01", "휴가규정", "사규", [("paragraph", "연차 15일")])])
    # Domain-only JSON (does not repeat the 13 upper classes)
    domain_only = {
        "domain_hint": "경비 정산 규정",
        "competency_questions": ["출장 식대 일일 한도는 얼마인가?"],
        "classes": [
            {
                "class_id": "ExpenseLimit",
                "label_ko": "경비한도",
                "parent_id": "Quantity",
                "definition": "항목별 경비 지출 상한 금액",
                "rigidity": "rigid",
                "origin": "induced",
            }
        ],
        "properties": [],
    }
    (tmp_path / APPROVED_FILENAME).write_text(json.dumps(domain_only, ensure_ascii=False), encoding="utf-8")

    tb = induce_tbox(conn, out_dir=tmp_path)
    assert tb.approval == "APPROVED"
    assert tb.domain_hint == "경비 정산 규정"
    assert UPPER_CLASS_IDS <= {c.class_id for c in tb.classes}
    assert "ExpenseLimit" in {c.class_id for c in tb.classes}

    # Corrupted approved JSON falls back cleanly to upper ontology
    (tmp_path / APPROVED_FILENAME).write_text("{not valid json", encoding="utf-8")
    fb = induce_tbox(conn, out_dir=tmp_path)
    assert fb.approval == "FALLBACK"
    assert {c.class_id for c in fb.classes} == UPPER_CLASS_IDS


# ───────── 5. Offline / empty / error fallback tests ─────────
def test_offline_empty_and_llm_failure_fallback_to_upper(monkeypatch, tmp_path):
    conn = _make_corpus_db([
        ("D01", "규정", "사규", [("paragraph", "샘플 텍스트입니다.")]),
    ])

    # 1) Offline mode -> upper ontology fallback
    monkeypatch.setenv("KMS_LLM_PROVIDER", "offline")
    monkeypatch.setattr(kms.llm, "_llm", None)
    tb_off = induce_tbox(conn, out_dir=tmp_path)
    assert tb_off.approval == "FALLBACK"
    assert {c.class_id for c in tb_off.classes} == UPPER_CLASS_IDS
    assert not (tmp_path / PROPOSAL_FILENAME).exists()

    # 2) Empty corpus -> upper ontology fallback with 0 LLM calls
    empty_conn = connect(":memory:")
    fake_ok = FakeLLM(_hr_proposal())
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake_ok)
    tb_empty = induce_tbox(empty_conn, out_dir=tmp_path)
    assert tb_empty.approval == "FALLBACK"
    assert fake_ok.calls == 0
    assert {c.class_id for c in tb_empty.classes} == UPPER_CLASS_IDS

    # 3) LLM exception -> upper ontology fallback
    fake_err = FakeLLM(ValueError("bad LLM JSON"))
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake_err)
    tb_err = induce_tbox(conn, out_dir=tmp_path)
    assert tb_err.approval == "FALLBACK"
    assert fake_err.calls == 1
    assert {c.class_id for c in tb_err.classes} == UPPER_CLASS_IDS


def test_induce_uses_kms_out_dir_env_when_out_dir_not_passed(monkeypatch, tmp_path):
    """cli.py calls induce_tbox(conn) with KMS_OUT_DIR=out/v2 (no out_dir arg)."""
    conn = _make_corpus_db([("H01", "휴가규정", "사규", [("paragraph", "연차 15일을 부여한다.")])])
    fake = FakeLLM(_hr_proposal())
    monkeypatch.setattr(v2_tbox, "get_llm", lambda: fake)
    monkeypatch.setenv("KMS_OUT_DIR", str(tmp_path))

    tb = induce_tbox(conn)
    assert tb.approval == "AUTO"
    assert (tmp_path / PROPOSAL_FILENAME).exists()


def test_validate_tbox_detects_direct_errors():
    bad = TBox(
        classes=[
            OntoClass(class_id="Concept", label_ko="루트", parent_id=None, definition="루트"),
            OntoClass(class_id="Channel", label_ko="채널", parent_id="Concept", definition="채널", rigidity="anti-rigid"),
            OntoClass(class_id="RigidSub", label_ko="강직", parent_id="Channel", definition="위반", rigidity="rigid"),
            OntoClass(class_id="CycA", label_ko="순환A", parent_id="CycB", definition="순환"),
            OntoClass(class_id="CycB", label_ko="순환B", parent_id="CycA", definition="순환"),
        ],
        properties=[
            OntoProperty(prop_id="bad_prop", label_ko="나쁜속성", kind="object", domain="Missing", range="AlsoMissing", definition="오류"),
        ],
    )
    errs = validate_tbox(bad)
    assert any("OntoClean" in e for e in errs)
    assert any("cycle" in e for e in errs)
    assert any("bad prop name" in e for e in errs)
    assert any("unknown domain" in e for e in errs)
    assert any("unknown object range" in e for e in errs)


def test_v1_tbox_model_backward_compatibility():
    from kms.v1.tbox import seed_tbox

    v1_tb = seed_tbox()
    assert v1_tb.domain_hint == ""
    assert v1_tb.competency_questions == []
    assert v1_tb.approval == ""
