"""Domain-neutral upper ontology for KMS v2 (OntoClean-annotated). Owner: Engineer_7.

Fixed 13 upper classes (1 root + 12 categories) and 18 common properties shared across
any policy, manual, HR, legal, or financial corpus. All induced domain classes in
``kms.v2.tbox`` must specialize one of these upper classes.

OntoClean rules enforced here and in ``kms.v2.tbox``:
- ``rigid`` (+R): instances keep the class identity across contexts (Concept, Agent,
  Policy, Procedure, Quantity, Schedule, Object, Document, Location, Term).
- ``non-rigid`` (-R): context-dependent concepts (ProcedureStep exists relative to a
  Procedure; Condition depends on the policy/context it qualifies).
- ``anti-rigid`` (~R): roles played contingently (Channel — a system or office acting as
  an access/delivery medium). A ``rigid`` class must NEVER subsume under an ``anti-rigid``
  parent (OC1).
- Mereology vs. taxonomy: ``ProcedureStep`` is related to ``Procedure`` via ``partOf`` /
  ``hasStep``, NEVER ``subClassOf``.
"""
from __future__ import annotations

from kms.models import OntoClass, OntoProperty, TBox

ROOT_CLASS_ID = "Concept"


def _c(
    class_id: str,
    label_ko: str,
    *,
    parent_id: str | None = ROOT_CLASS_ID,
    definition: str,
    rigidity: str = "rigid",
) -> OntoClass:
    return OntoClass(
        class_id=class_id,
        label_ko=label_ko,
        parent_id=parent_id,
        definition=definition,
        rigidity=rigidity,
        origin="seed",
    )


def _p(
    prop_id: str,
    label_ko: str,
    kind: str,
    domain: str,
    rng: str,
    definition: str,
    *,
    functional: bool = False,
    transitive: bool = False,
) -> OntoProperty:
    return OntoProperty(
        prop_id=prop_id,
        label_ko=label_ko,
        kind=kind,
        domain=domain,
        range=rng,
        definition=definition,
        functional=functional,
        transitive=transitive,
        origin="seed",
    )


UPPER_CLASSES: tuple[OntoClass, ...] = (
    _c(
        "Concept",
        "최상위개념",
        parent_id=None,
        definition="모든 상위 온톨로지 및 도메인 개념의 최상위 루트 클래스",
    ),
    _c(
        "Agent",
        "주체·조직",
        definition="업무·규정의 주체가 되는 사람, 직군, 역할, 조직, 기관 또는 시스템",
    ),
    _c(
        "Policy",
        "규정·정책",
        definition="조직·제도가 정한 규정, 정책, 운영기준, 지침 또는 제한 규칙",
    ),
    _c(
        "Procedure",
        "절차",
        definition="신청, 승인, 발급, 처리 등 정해진 순서를 따르는 업무 절차·프로세스",
    ),
    _c(
        "ProcedureStep",
        "절차단계",
        definition="업무 절차(Procedure)를 구성하는 개별 실행 단계(순서 보유, partOf로 연결)",
        rigidity="non-rigid",
    ),
    _c(
        "Condition",
        "조건·예외",
        definition="규정·절차의 적용 자격, 전제조건, 제한사항 또는 예외 단서",
        rigidity="non-rigid",
    ),
    _c(
        "Quantity",
        "수치·기준량",
        definition="금액, 비율(%), 기간(일·개월·년), 횟수, 한도 등 정량적 기준 값",
    ),
    _c(
        "Schedule",
        "일정·시간대",
        definition="시각, 운영시간대, 마감기한, 주기 등 시간적 구간·일정",
    ),
    _c(
        "Object",
        "대상·항목",
        definition="규정·절차가 적용되는 대상(상품, 제도, 서비스, 자산, 복리후생, 시설 등)",
    ),
    _c(
        "Document",
        "문서·서식",
        definition="규정·절차에서 요구되거나 산출되는 문서, 신청서, 증빙서류, 양식",
    ),
    _c(
        "Channel",
        "채널·수단",
        definition="업무·서비스를 이용하거나 접수하는 경로·매체·수단(시스템, 포털, 창구 등 역할)",
        rigidity="anti-rigid",
    ),
    _c(
        "Location",
        "장소·권역",
        definition="국가, 지역, 권역, 사업장, 지점 등 공간적·관할적 범위",
    ),
    _c(
        "Term",
        "용어",
        definition="문서에서 정의되거나 설명되는 전문 용어, 약어 또는 개념 항목",
    ),
)

_S = "xsd:string"
_D = "xsd:decimal"
_I = "xsd:integer"
_T = "xsd:time"

UPPER_PROPERTIES: tuple[OntoProperty, ...] = (
    # Object properties
    _p(
        "partOf",
        "부분이다",
        "object",
        "Concept",
        "Concept",
        "구성·소속·포함 관계(이행적). 예: 절차단계 partOf 절차, 지역 partOf 권역",
        transitive=True,
    ),
    _p(
        "appliesTo",
        "적용 대상",
        "object",
        "Concept",
        "Concept",
        "규정·절차·조건·기준이 적용되는 주체, 대상 또는 권역",
    ),
    _p(
        "hasCondition",
        "적용 조건",
        "object",
        "Concept",
        "Condition",
        "규정·절차·대상·수치에 부과되는 자격, 제한 또는 예외 조건",
    ),
    _p(
        "hasStep",
        "단계를 가진다",
        "object",
        "Procedure",
        "ProcedureStep",
        "업무 절차(Procedure)가 포함하는 개별 실행 단계",
    ),
    _p(
        "hasQuantity",
        "수치·기준량",
        "object",
        "Concept",
        "Quantity",
        "주체·규정·대상·조건이 가지는 금액, 비율, 기간, 횟수 등의 정량 기준",
    ),
    _p(
        "hasSchedule",
        "일정·시간대",
        "object",
        "Concept",
        "Schedule",
        "주체·규정·절차·대상이 가지는 운영시간대, 마감기한 또는 주기",
    ),
    _p(
        "requires",
        "필요 요건",
        "object",
        "Concept",
        "Concept",
        "절차·규정·채널·대상이 요구하는 서류, 조건, 인증수단 또는 선행 절차",
    ),
    _p(
        "approvedBy",
        "승인·관할 주체",
        "object",
        "Concept",
        "Agent",
        "규정·절차·신청·문서를 승인하거나 관할하는 주체·조직",
    ),
    _p(
        "availableOn",
        "이용 가능 채널",
        "object",
        "Concept",
        "Channel",
        "대상·절차·서비스를 이용할 수 있는 채널 또는 수단",
    ),
    _p(
        "locatedIn",
        "소재·관할 지역",
        "object",
        "Concept",
        "Location",
        "주체·대상·규정이 속하거나 관할되는 장소, 국가 또는 권역",
    ),
    _p(
        "hasDocument",
        "관련 문서·서식",
        "object",
        "Concept",
        "Document",
        "규정·절차·대상에 연결된 신청서, 증빙서류, 양식 또는 근거문서",
    ),
    # Datatype properties
    _p(
        "value",
        "수치 값",
        "datatype",
        "Quantity",
        _D,
        "정량 기준(Quantity)의 숫자 값(금액·비율·기간·횟수 등)",
        functional=True,
    ),
    _p(
        "unit",
        "단위",
        "datatype",
        "Quantity",
        _S,
        "정량 기준(Quantity)의 단위(%, 원, USD, 일, 개월, 년, 회 등)",
        functional=True,
    ),
    _p(
        "startTime",
        "시작시각",
        "datatype",
        "Schedule",
        _T,
        "일정·시간대(Schedule)의 시작 시각(HH:MM[:SS])",
        functional=True,
    ),
    _p(
        "endTime",
        "종료시각",
        "datatype",
        "Schedule",
        _T,
        "일정·시간대(Schedule)의 종료 시각(HH:MM[:SS])",
        functional=True,
    ),
    _p(
        "duration",
        "기간·주기",
        "datatype",
        "Schedule",
        _S,
        "일정(Schedule)의 기간·주기 표현(예: T+2, 30일, 매월 1일, 연 1회)",
        functional=True,
    ),
    _p(
        "stepOrder",
        "단계순서",
        "datatype",
        "ProcedureStep",
        _I,
        "절차단계(ProcedureStep)의 실행 순서 번호(1, 2, 3...)",
        functional=True,
    ),
    _p(
        "description",
        "설명",
        "datatype",
        "Concept",
        _S,
        "항목: 값 형태 서술, 용어 정의 또는 일반 설명",
    ),
)

UPPER_CLASS_IDS: frozenset[str] = frozenset(c.class_id for c in UPPER_CLASSES)
UPPER_CATEGORY_IDS: frozenset[str] = frozenset(c.class_id for c in UPPER_CLASSES if c.parent_id == ROOT_CLASS_ID)
UPPER_PROPERTY_IDS: frozenset[str] = frozenset(p.prop_id for p in UPPER_PROPERTIES)


def upper_tbox() -> TBox:
    """Return a fresh TBox containing only the domain-neutral upper ontology."""
    return TBox(
        classes=[c.model_copy() for c in UPPER_CLASSES],
        properties=[p.model_copy() for p in UPPER_PROPERTIES],
    )


def is_upper_class(class_id: str) -> bool:
    return class_id in UPPER_CLASS_IDS


def upper_ancestor(class_id: str, tbox: TBox) -> str | None:
    """Return the top-level upper category (direct child of Concept) for ``class_id``.

    Returns ``ROOT_CLASS_ID`` if ``class_id == ROOT_CLASS_ID``, or ``None`` if unreachable.
    """
    if class_id == ROOT_CLASS_ID:
        return ROOT_CLASS_ID
    parent_of = {c.class_id: c.parent_id for c in tbox.classes}
    seen: set[str] = set()
    cur: str | None = class_id
    while cur and cur not in seen:
        if cur in UPPER_CATEGORY_IDS:
            return cur
        seen.add(cur)
        cur = parent_of.get(cur)
    return None
