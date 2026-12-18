# v2: started as a copy of kms/v1 — being rewritten per TASKS/V2_*.md. Do not import kms.v1 from here.
"""TBox: domain-core seed (OntoClean-annotated) + LLM-assisted induction. Owner: Engineer_1."""
from __future__ import annotations

import json
import re
import sqlite3

from pydantic import BaseModel, Field

from kms.llm import OfflineCacheMiss, get_llm
from kms.models import OntoClass, OntoProperty, TBox


def _c(cid, ko, parent="DomainConcept", defn=None, rig="rigid"):
    return OntoClass(class_id=cid, label_ko=ko, parent_id=parent, definition=defn, rigidity=rig, origin="seed")


def _p(pid, ko, kind, domain, rng, defn=None, functional=False, transitive=False):
    return OntoProperty(prop_id=pid, label_ko=ko, kind=kind, domain=domain, range=rng, definition=defn,
                        functional=functional, transitive=transitive, origin="seed")


def seed_tbox() -> TBox:
    """Core classes/properties (CONTRACT §도메인 코어 TBox).

    OntoClean: classes whose instances keep the property in every world are `rigid` (거래소, 주문유형 ...);
    `Channel` is a role played by a system/organisation (HTS이면서 영업점이 아님) → `anti-rigid`;
    `ProcedureStep` exists only relative to a Procedure → `non-rigid` (not essential to its bearer, not anti-rigid).
    A rigid class never sits under an anti-rigid one (checked again in `merge_proposal`).
    """
    classes = [
        OntoClass(class_id="DomainConcept", label_ko="업무개념", parent_id=None, origin="seed",
                  definition="증권 매매·인증 업무 도메인의 모든 개념의 최상위 클래스"),
        _c("Market", "시장", defn="증권이 거래되는 시장(국내 거래소 시장 또는 해외 시장)"),
        _c("Exchange", "거래소", "Market", "매매체결 기능을 제공하는 거래소·대체거래소 (KRX, NXT)"),
        _c("ForeignExchange", "해외거래소", "Exchange", "해외 소재 거래소"),
        _c("TradingSession", "매매시간대", defn="주문접수·체결이 이루어지는 장 구분(정규장, 시간외, 프리·애프터마켓, 동시호가)"),
        _c("RegularSession", "정규장", "TradingSession", "거래소의 정규(메인) 매매시간대"),
        _c("ExtendedHoursSession", "시간외·확장시장", "TradingSession", "장전·장후 시간외, 프리마켓, 애프터마켓"),
        _c("AuctionSession", "단일가·동시호가", "TradingSession", "단일가매매 또는 동시호가 구간"),
        _c("OrderType", "주문유형", defn="지정가, 시장가, 조건부지정가 등 호가 유형"),
        _c("OrderCondition", "주문조건", defn="IOC, FOK, 예약주문 등 주문에 붙는 체결조건·접수방식"),
        _c("PriceLimit", "가격제한폭", defn="일일 가격 변동 허용 범위(상·하한가, 주문호가제한)"),
        _c("TickSize", "호가단위", defn="가격대별 최소 호가 간격"),
        _c("Charge", "비용·세금", defn="수수료·세금 등 거래에 부과되는 금액"),
        _c("Fee", "수수료", "Charge", "증권사/거래소가 부과하는 수수료"),
        _c("Tax", "세금", "Charge", "거래세·인지세·양도소득세 등"),
        _c("Margin", "증거금", defn="주문 시 필요한 증거금(률)"),
        _c("Settlement", "결제", defn="체결 후 대금·증권 결제 주기(T+N)"),
        _c("SecurityProduct", "증권상품", defn="거래 대상 증권(주식, 예탁증권, ETF/ETN 등)"),
        _c("Country", "국가", defn="시장이 속한 국가"),
        _c("Currency", "통화", defn="거래·결제 통화"),
        _c("AuthMethod", "인증수단", defn="간편인증, 공동인증서 등 본인확인 수단"),
        _c("Channel", "거래채널", defn="HTS/MTS/영업점 등 주문·접속 채널 (역할)", rig="anti-rigid"),
        _c("Procedure", "절차", defn="발급·신청·등록 등 단계가 있는 업무 절차"),
        _c("ProcedureStep", "절차단계", defn="절차의 한 단계(순서 보유)", rig="non-rigid"),
        _c("Rule", "규정", defn="업무규정·운영기준·제한조건"),
        _c("Term", "용어", defn="용어집 항목"),
    ]
    S, D, I, T = "xsd:string", "xsd:decimal", "xsd:integer", "xsd:time"
    props = [
        _p("partOf", "부분이다", "object", "DomainConcept", "DomainConcept", "구성/포함 관계(이행적)", transitive=True),
        _p("tradedOn", "거래되는 거래소", "object", "SecurityProduct", "Exchange"),
        _p("hasSession", "매매시간대를 가진다", "object", "Market", "TradingSession"),
        _p("allowsOrderType", "허용 주문유형", "object", "Market", "OrderType"),
        _p("allowsCondition", "허용 주문조건", "object", "Market", "OrderCondition"),
        _p("requiresAuth", "요구 인증수단", "object", "Channel", "AuthMethod"),
        _p("availableOn", "이용 가능 채널", "object", "AuthMethod", "Channel"),
        _p("hasStep", "단계를 가진다", "object", "Procedure", "ProcedureStep"),
        _p("appliesTo", "적용 대상", "object", "Rule", "DomainConcept"),
        _p("hasPriceLimit", "가격제한폭", "object", "Market", "PriceLimit"),
        _p("hasTickSize", "호가단위", "object", "Market", "TickSize"),
        _p("hasCharge", "비용·세금", "object", "Market", "Charge"),
        _p("hasMargin", "증거금", "object", "Market", "Margin"),
        _p("hasSettlement", "결제주기", "object", "Market", "Settlement"),
        _p("locatedIn", "소재 국가", "object", "Market", "Country"),
        _p("usesCurrency", "거래 통화", "object", "Market", "Currency"),
        _p("startTime", "시작시각", "datatype", "TradingSession", T, "구간 시작(HH:MM[:SS])", functional=True),
        _p("endTime", "종료시각", "datatype", "TradingSession", T, "구간 종료(HH:MM[:SS])", functional=True),
        _p("rate", "요율(%)", "datatype", "Charge", D, "수수료율·세율 (%)", functional=True),
        _p("amount", "금액", "datatype", "DomainConcept", D, "고정 금액(원/외화)", functional=True),
        _p("limitPct", "가격제한폭(%)", "datatype", "PriceLimit", D, "기준가 대비 허용 변동률", functional=True),
        _p("marginRate", "증거금률(%)", "datatype", "Margin", D, functional=True),
        _p("thresholdPct", "기준비율(%)", "datatype", "Rule", D, "운영기준 한도 비율", functional=True),
        _p("settlementDays", "결제일수(T+N)", "datatype", "Settlement", I, functional=True),
        _p("stepOrder", "단계순서", "datatype", "ProcedureStep", I, functional=True),
        _p("description", "설명", "datatype", "DomainConcept", S, "항목: 값 형태 서술"),
    ]
    return TBox(classes=classes, properties=props)


# ───────── induction ─────────
class TBoxProposal(BaseModel):
    classes: list[OntoClass] = Field(default_factory=list)
    properties: list[OntoProperty] = Field(default_factory=list)
    rationale: str = ""


_SYS = """당신은 온톨로지 엔지니어다. 증권사 교육자료/업무매뉴얼 문서 요약과 현재 TBox(시드)를 보고,
시드에 **추가할** 하위클래스/속성만 제안하라 (기존 class_id/prop_id 재정의 금지).
기준(OntoClean): (1) 인스턴스가 어떤 상황에서도 그 클래스에 속하면 rigid, 역할/상태(채널, 고객등급 등)는 anti-rigid,
그 사이는 non-rigid. rigid 클래스는 anti-rigid 클래스의 하위가 될 수 없다. (2) 하위클래스는 반드시 is-a 여야 하며 part-of 가 아니다.
(3) class_id는 CamelCase 영문, prop_id는 camelCase 영문, label_ko는 한국어. (4) 문서에 근거 없는 클래스는 제안하지 않는다.
parent_id는 기존 클래스(또는 제안 클래스)여야 한다. 모든 항목에 definition 을 쓰라. origin 은 'induced'."""

_CAMEL = re.compile(r"^[A-Z][A-Za-z0-9]+$")
_LCAMEL = re.compile(r"^[a-z][A-Za-z0-9]+$")


def merge_proposal(base: TBox, prop: TBoxProposal) -> tuple[TBox, list[str]]:
    """Validate + merge LLM proposal. Returns (merged TBox, rejection notes)."""
    notes: list[str] = []
    classes = {c.class_id: c for c in base.classes}
    labels = {c.label_ko for c in base.classes}
    props = {p.prop_id: p for p in base.properties}
    plabels = {p.label_ko for p in base.properties}
    for c in sorted(prop.classes, key=lambda x: x.class_id):
        if c.class_id in classes or c.label_ko in labels:
            notes.append(f"dup class {c.class_id}"); continue
        if not _CAMEL.match(c.class_id):
            notes.append(f"bad class name {c.class_id}"); continue
        if not c.definition or not c.parent_id or c.parent_id not in classes:
            notes.append(f"class {c.class_id}: missing definition/unknown parent {c.parent_id}"); continue
        if c.rigidity == "rigid" and classes[c.parent_id].rigidity == "anti-rigid":
            notes.append(f"class {c.class_id}: OntoClean violation (rigid under anti-rigid)"); continue
        classes[c.class_id] = c.model_copy(update={"origin": "induced"}); labels.add(c.label_ko)
    xsd = {"xsd:string", "xsd:decimal", "xsd:integer", "xsd:time", "xsd:date", "xsd:boolean", "xsd:duration"}
    for p in sorted(prop.properties, key=lambda x: x.prop_id):
        if p.prop_id in props or p.label_ko in plabels:
            notes.append(f"dup prop {p.prop_id}"); continue
        if not _LCAMEL.match(p.prop_id):
            notes.append(f"bad prop name {p.prop_id}"); continue
        if p.domain not in classes or (p.kind == "object" and p.range not in classes) or \
                (p.kind == "datatype" and p.range not in xsd):
            notes.append(f"prop {p.prop_id}: bad domain/range"); continue
        props[p.prop_id] = p.model_copy(update={"origin": "induced"}); plabels.add(p.label_ko)
    return TBox(classes=list(classes.values()), properties=list(props.values())), notes


def _doc_summaries(conn: sqlite3.Connection, per_doc: int = 6, width: int = 300) -> str:
    out = []
    for (doc_id, title) in conn.execute("SELECT doc_id, title FROM document ORDER BY doc_id"):
        rows = conn.execute(
            "SELECT text FROM chunk WHERE doc_id=? AND kind IN ('heading','paragraph') ORDER BY length(text) DESC, chunk_id LIMIT ?",
            (doc_id, per_doc)).fetchall()
        out.append(f"## {doc_id} {title}\n" + "\n".join("- " + r[0][:width].replace("\n", " ") for r in rows))
    return "\n".join(out)


def induce_tbox(conn: sqlite3.Connection) -> TBox:
    """seed + LLM-proposed subclasses/properties (offline or any failure → seed)."""
    seed = seed_tbox()
    llm = get_llm()
    if llm.offline:
        return seed
    summary = _doc_summaries(conn)
    if not summary.strip():
        return seed
    user = ("현재 TBox:\n" + json.dumps({"classes": [(c.class_id, c.label_ko, c.parent_id, c.rigidity) for c in seed.classes],
                                         "properties": [(p.prop_id, p.domain, p.range) for p in seed.properties]},
                                        ensure_ascii=False) + "\n\n문서 대표 청크:\n" + summary)
    try:
        proposal = llm.complete_json(_SYS, user, TBoxProposal)
    except (OfflineCacheMiss, ValueError):
        return seed
    merged, _notes = merge_proposal(seed, proposal)
    return merged
