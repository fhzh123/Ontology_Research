"""Tier-A structural gate (report Finding 1–3, §2, §5). LLM calls: 0.

Reads a built KMS SQLite file read-only (`?mode=ro`) and writes `gate_tierA.json`:

    {"systems": {"v1": {"<metric>": {"value", "threshold", "pass", "definition"}}, "v2": {...}}}

Definitions follow the Study 2 consensus (OntoScore-v2.1 + R2 deterministic checks).
Draft thresholds are uncalibrated (single corpus). Owner: Engineer_9.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

# Generic catch-all text properties (GTS numerator). Failed `formula` values are added at runtime.
GENERIC_TEXT_PROPS = frozenset({"description", "note", "summary", "comment"})
# Value-node / auxiliary classes: direct instantiation is intended upper-ontology design.
AUX_VALUE_CLASSES = frozenset({"Quantity", "Schedule", "Condition", "ProcedureStep", "Term"})
# Policy-flag abstract classes (schema has no `abstract` column). AVR counts direct instances
# of these classes when the class is also non-leaf.
ABSTRACT_POLICY_CLASSES = frozenset({
    "Concept", "DomainConcept", "Object", "Policy", "Agent", "Location", "Document", "Channel", "Event",
})
ROOT_DOMAINS = frozenset({"Concept", "DomainConcept"})

# Lexical validity a correct exporter would accept (R1 CR_true). Boolean/date/duration
# are included so CR_true measures the data, not export.py::_typed() gaps.
_LEX = {
    "xsd:time": re.compile(r"^([01]?\d|2[0-3]):[0-5]\d(:[0-5]\d)?$"),
    "xsd:date": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "xsd:boolean": re.compile(r"^(true|false|1|0)$", re.I),
    "xsd:duration": re.compile(r"^-?P(?=\d|T\d)(\d+Y)?(\d+M)?(\d+D)?(T(\d+H)?(\d+M)?(\d+(\.\d+)?S)?)?$"),
}
_FORMULA_OK = re.compile(
    r"^(?:ratio|per|min|max|sum)\s*\(|"
    r"^[\w.\s%원$€£¥/:+\-*<>=()]+$",
    re.I,
)
_CATEGORY_NAME = re.compile(r"(Category)$")
_CATEGORY_IDS = frozenset({"CustomerType"})

# OntoClean meta-properties for domain-neutral upper classes.
# rigidity is read from onto_class; I/U/D default from this table, then inherit.
# I: + identity, - no identity (categories). U: + unity. D: + dependent.
_UPPER_META: dict[str, dict[str, str]] = {
    "Concept":        {"I": "-", "U": "-", "D": "-"},
    "Agent":          {"I": "+", "U": "+", "D": "-"},
    "Policy":         {"I": "+", "U": "-", "D": "-"},
    "Procedure":      {"I": "+", "U": "+", "D": "-"},
    "ProcedureStep":  {"I": "-", "U": "-", "D": "+"},
    "Condition":      {"I": "-", "U": "-", "D": "+"},
    "Quantity":       {"I": "+", "U": "-", "D": "-"},
    "Schedule":       {"I": "+", "U": "-", "D": "-"},
    "Object":         {"I": "+", "U": "+", "D": "-"},
    "Document":       {"I": "+", "U": "+", "D": "-"},
    "Channel":        {"I": "-", "U": "-", "D": "+"},
    "Location":       {"I": "+", "U": "+", "D": "-"},
    "Term":           {"I": "+", "U": "-", "D": "-"},
    "Event":          {"I": "+", "U": "+", "D": "-"},
    "Category":       {"I": "-", "U": "-", "D": "-"},
}

# Query / answer path files. A real LCWA reader SELECTs coverage_statement here.
_QUERY_PATH_GLOBS = (
    "kms/v1/router.py",
    "kms/v2/router.py",
    "kms/v2/retrieve.py",
    "kms/v2/evidence.py",
    "kms/v2/cards.py",
    "kms/store/tier1.py",
    "kms/query/*.py",
)

THRESHOLDS = {
    "cr_true": (">= 0.99", lambda v: v >= 0.99),
    "ontoclean_violations": ("== 0", lambda v: v == 0),
    "acyclic": ("== true", lambda v: bool(v) is True),
    "lir_star": (">= 0.80", lambda v: v >= 0.80),
    "avr": ("<= 0.02 (abstract direct ≈ 0)", lambda v: v <= 0.02),
    "gts": ("<= 0.10", lambda v: v <= 0.10),
    "root_domain_share": ("<= 0.20", lambda v: v <= 0.20),
    "u_prop_given_class": (">= 0.50 (draft)", lambda v: v >= 0.50),
    "description_dump_rate": ("<= 0.10", lambda v: v <= 0.10),
    "alias_resolution_rate": (">= 0.95", lambda v: v >= 0.95),
    "orphan_rate": ("<= 0.02", lambda v: v <= 0.02),
    "cross_doc_entity_rate": (">= 0.20 (draft)", lambda v: v >= 0.20),
    "cross_doc_jaccard": ("paired min >= 0.10 (draft)", lambda v: (v or {}).get("paired_min", 0.0) >= 0.10),
    "lcwa_wiring": ("generated>0 and approved>0 and read_path", lambda v: bool(
        (v or {}).get("generated") and (v or {}).get("approved") and (v or {}).get("read_path"))),
    "tsc_typed": (">= 0.30 (draft alarm; drop triggers Tier-B)", lambda v: v >= 0.30),
    "citation_overrun": ("== 0", lambda v: v == 0),
    "unmodeled_condition_rate": ("<= 0.05 (draft)", lambda v: v <= 0.05),
}

DEFINITIONS = {
    "cr_true": (
        "어휘 적합률 CR_true = 1 − (선언 range의 어휘 공간에 맞지 않는 datatype 클레임 수) / (datatype 클레임 수). "
        "boolean/date/duration 어휘를 포함하므로 exporter 직렬화 버그와 분리된다."
    ),
    "ontoclean_violations": (
        "OntoClean 4제약 위반 건수: (1) 강직성 — rigid 클래스가 anti-rigid 부모 아래 있으면 위반, "
        "(2) 동일성 — +I 부모 아래 −I(범주) 자식, (3) 단일성 — +U 부모 아래 −U 자식, "
        "(4) 의존성 — +D 부모 아래 −D 자식. I/U/D는 상위 클래스 표에서 상속하고, "
        "CustomerType 및 이름이 Category로 끝나는 클래스는 −I 범주로 본다(Finding 3)."
    ),
    "acyclic": "클래스 parent_id 그래프에 순환이 없으면 true.",
    "lir_star": (
        "LIR* = 잎 클래스에 붙은 주(primary) 엔티티 / 주 엔티티. "
        "주 엔티티 = 구조적 재화 테스트를 통과하지 못한 엔티티. "
        "재화: 다른 클레임의 object로 참조되고, 자신은 object 속성의 subject가 아니며 리터럴만 가진 노드. "
        "Justified-General(MDL) 근사는 적용하지 않는다(적용해도 현재 빌드는 0.80 미달)."
    ),
    "avr": (
        "AVR = (정책상 abstract 클래스이면서 비리프인 클래스에 직속된 엔티티 수) / 전체 엔티티. "
        "스키마에 abstract 컬럼이 없어 Concept/Object/Policy/Agent/Location/Document/Channel/Event "
        "(및 DomainConcept)를 abstract로 본다. Quantity/Schedule/Condition/Procedure는 값·절차 노드라 AVR에서 제외."
    ),
    "gts": (
        "GTS(범용 텍스트 점유율) = (description 등 범용 텍스트 속성 클레임 + 파싱 실패한 formula 클레임) / 전체 클레임."
    ),
    "root_domain_share": "domain이 Concept(또는 DomainConcept)인 속성에 붙은 클레임 / 전체 클레임.",
    "u_prop_given_class": (
        "Theil 불확실성 계수 U(prop|class) = (H(prop) − H(prop|subject class)) / H(prop). "
        "주어 클래스를 알 때 속성 불확실성이 얼마나 줄어드는지. 이름 전단에 불변."
    ),
    "description_dump_rate": "prop_id = description 인 클레임 / 전체 클레임.",
    "alias_resolution_rate": "entity_alias 행 수 / (entity_alias 행 수 + unresolved_alias 행 수).",
    "orphan_rate": "subject 또는 object로 어떤 클레임에도 등장하지 않는 엔티티 / 전체 엔티티.",
    "cross_doc_entity_rate": (
        "클레임 provenance가 서로 다른 문서 2개 이상에 걸친 subject 엔티티 / 전체 엔티티."
    ),
    "cross_doc_jaccard": (
        "문서별 엔티티 집합(그 문서 provenance를 가진 subject)의 Jaccard. "
        "topic 토큰이 겹치는 교육자료↔업무매뉴얼 쌍을 paired로 보고 min/max를 게이트에 쓴다."
    ),
    "lcwa_wiring": (
        "coverage_statement 생성 건수, approved_by가 채워진 건수, "
        "질의 경로 소스(kms/v1|v2 router·retrieve·evidence, store/tier1, query)가 "
        "coverage_statement를 읽는지 여부."
    ),
    "tsc_typed": (
        "TSC_typed = description을 제외한 클레임 스팬이 덮는 비제목(chunk.kind≠heading) 코퍼스 문자 / "
        "비제목 코퍼스 문자. 스팬은 claim_provenance의 문서 단위 start/end."
    ),
    "citation_overrun": (
        "value_text 길이가 연결된 quote 길이보다 긴 클레임 수(인용 길이 초과). 2배 초과 건수는 보조 값."
    ),
    "unmodeled_condition_rate": "has_unmodeled_condition=1 인 클레임 / 전체 클레임.",
}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def open_ro(path: Path | str) -> sqlite3.Connection:
    """Open a KMS DB read-only. Never creates WAL files or applies schema."""
    p = Path(path).resolve()
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _shannon(counter: Counter) -> float:
    n = sum(counter.values())
    if not n:
        return 0.0
    return -sum((v / n) * math.log2(v / n) for v in counter.values() if v)


def _children(parent: dict[str, str | None]) -> dict[str, list[str]]:
    ch: dict[str, list[str]] = defaultdict(list)
    for c, p in parent.items():
        if p:
            ch[p].append(c)
    return ch


def _leaves(parent: dict[str, str | None]) -> set[str]:
    kids = _children(parent)
    return {c for c in parent if not kids.get(c)}


def _descendants(root: str, children: dict[str, list[str]]) -> set[str]:
    out, st = set(), [root]
    while st:
        x = st.pop()
        for k in children.get(x, []):
            if k not in out:
                out.add(k)
                st.append(k)
    return out


def _acyclic(parent: dict[str, str | None]) -> bool:
    for start in parent:
        seen, cur = set(), start
        while cur:
            if cur in seen:
                return False
            seen.add(cur)
            cur = parent.get(cur)
    return True


def _upper_of(cid: str, parent: dict[str, str | None]) -> str:
    seen = set()
    cur = cid
    while cur and cur not in seen:
        seen.add(cur)
        if cur in _UPPER_META:
            return cur
        cur = parent.get(cur)
    return cid


def _meta(cid: str, parent: dict[str, str | None], rigidity: dict[str, str]) -> dict[str, str]:
    if cid in _CATEGORY_IDS or _CATEGORY_NAME.search(cid or ""):
        return {"R": rigidity.get(cid, "rigid"), "I": "-", "U": "-", "D": "-"}
    anc = _upper_of(cid, parent)
    base = dict(_UPPER_META.get(anc, {"I": "+", "U": "-", "D": "-"}))
    base["R"] = rigidity.get(cid, "rigid")
    return base


def _lexically_ok(rng: str, value_text, value_num) -> bool:
    if rng == "xsd:decimal":
        return value_num is not None
    if rng == "xsd:integer":
        return value_num is not None and float(value_num).is_integer()
    if rng in _LEX:
        return bool(_LEX[rng].match((value_text or "").strip()))
    return True


def _formula_ok(value_text: str | None) -> bool:
    t = (value_text or "").strip()
    if not t or len(t) > 200:
        return False
    return bool(_FORMULA_OK.match(t))


def _merge_coverage(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    ivs = sorted(intervals)
    total = 0
    cs, ce = ivs[0]
    for a, b in ivs[1:]:
        if a <= ce:
            ce = max(ce, b)
        else:
            total += max(0, ce - cs)
            cs, ce = a, b
    total += max(0, ce - cs)
    return total


def _span_coverage(conn: sqlite3.Connection, typed_only: bool) -> float:
    rows = conn.execute(
        """SELECT cp.doc_id, cp.span_start, cp.span_end, c.prop_id
           FROM claim_provenance cp JOIN claim c USING(claim_id)"""
    ).fetchall()
    spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for d, a, b, p in rows:
        if typed_only and p in GENERIC_TEXT_PROPS:
            continue
        if a is None or b is None:
            continue
        spans[d].append((int(a), int(b)))
    cov = tot = 0
    for d, a, b in conn.execute(
        "SELECT doc_id, char_start, char_end FROM chunk WHERE kind <> 'heading'"
    ):
        tot += b - a
        iv = [(max(a, x), min(b, y)) for x, y in spans.get(d, []) if y > a and x < b]
        cov += _merge_coverage(iv)
    return (cov / tot) if tot else 0.0


def _lcwa_read_path(repo: Path | None = None) -> tuple[bool, list[str]]:
    root = repo or _repo_root()
    hits: list[str] = []
    files: list[Path] = []
    for g in _QUERY_PATH_GLOBS:
        files.extend(root.glob(g))
    for p in files:
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"\bcoverage_statement\b", text) and re.search(
            r"\b(SELECT|FROM|JOIN)\b", text, re.I
        ):
            hits.append(str(p.relative_to(root)))
    return (bool(hits), hits)


def _topic_tokens(topic: str | None) -> set[str]:
    return {t.lower() for t in re.findall(r"[A-Za-z0-9가-힣]{2,}", topic or "")}


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    u = a | b
    return (len(a & b) / len(u)) if u else 0.0


def _metric(name: str, value, extra: dict | None = None) -> dict:
    thr, pred = THRESHOLDS[name]
    try:
        ok = bool(pred(value))
    except Exception:
        ok = False
    out = {"value": value, "threshold": thr, "pass": ok, "definition": DEFINITIONS[name]}
    if extra:
        out["detail"] = extra
    return out


def measure(conn: sqlite3.Connection, repo: Path | None = None) -> dict:
    """Compute every Tier-A metric for one open connection. Returns metric-name → record."""
    parent = {r["class_id"]: r["parent_id"] for r in conn.execute("SELECT class_id, parent_id FROM onto_class")}
    rigidity = {r["class_id"]: r["rigidity"] for r in conn.execute("SELECT class_id, rigidity FROM onto_class")}
    children = _children(parent)
    leaves = _leaves(parent)
    props = {
        r["prop_id"]: {"kind": r["kind"], "domain": r["domain"], "range": r["range"]}
        for r in conn.execute("SELECT prop_id, kind, domain, range FROM onto_property")
    }
    ent = {r["entity_id"]: r["class_id"] for r in conn.execute("SELECT entity_id, class_id FROM entity")}
    claims = list(conn.execute(
        """SELECT claim_id, subject_id, prop_id, object_id, value_text, value_num,
                  has_unmodeled_condition, status FROM claim"""
    ))
    n_ent = len(ent)
    n_claim = len(claims)

    # --- CR_true ---
    dt_rows = [(props[c["prop_id"]]["range"], c["value_text"], c["value_num"])
               for c in claims if c["prop_id"] in props and props[c["prop_id"]]["kind"] == "datatype"]
    bad_lex = sum(1 for rng, vt, vn in dt_rows if not _lexically_ok(rng, vt, vn))
    cr_true = (1 - bad_lex / len(dt_rows)) if dt_rows else 1.0

    # --- OntoClean 4 + acyclicity ---
    oc_items: list[str] = []
    for cid, pid in parent.items():
        if not pid or pid not in parent:
            continue
        cm, pm = _meta(cid, parent, rigidity), _meta(pid, parent, rigidity)
        if cm["R"] == "rigid" and pm["R"] == "anti-rigid":
            oc_items.append(f"OC1 rigidity: {cid} ⊂ {pid}")
        if pm["I"] == "+" and cm["I"] == "-":
            oc_items.append(f"OC2 identity: {cid} ⊂ {pid}")
        if pm["U"] == "+" and cm["U"] == "-":
            oc_items.append(f"OC3 unity: {cid} ⊂ {pid}")
        if pm["D"] == "+" and cm["D"] == "-":
            oc_items.append(f"OC4 dependence: {cid} ⊂ {pid}")
    acyclic = _acyclic(parent)

    # --- LIR* structural reification ---
    obj_targets = {c["object_id"] for c in claims if c["object_id"]}
    subj_obj = defaultdict(set)
    for c in claims:
        kind = props.get(c["prop_id"], {}).get("kind")
        if kind:
            subj_obj[c["subject_id"]].add(kind)
    reified = {e for e in ent if e in obj_targets and "object" not in subj_obj.get(e, set())}
    primary = [e for e in ent if e not in reified]
    lir_star = (sum(1 for e in primary if ent[e] in leaves) / len(primary)) if primary else 1.0
    lir_raw = (sum(1 for c in ent.values() if c in leaves) / n_ent) if n_ent else 1.0

    # R7 diagnostic: exclude Quantity/Schedule/Condition/ProcedureStep and their subclasses.
    r7_roots = frozenset({"Quantity", "Schedule", "Condition", "ProcedureStep"})
    r7_closure = set(r7_roots)
    for a in list(r7_roots):
        r7_closure |= _descendants(a, children)
    non_aux = [e for e, c in ent.items() if c not in r7_closure]
    lir_r7 = (sum(1 for e in non_aux if ent[e] in leaves) / len(non_aux)) if non_aux else 1.0
    non_aux_cls = [e for e, c in ent.items() if c not in AUX_VALUE_CLASSES]
    lir_r2 = (sum(1 for e in non_aux_cls if ent[e] in leaves) / len(non_aux_cls)) if non_aux_cls else 1.0

    # --- AVR ---
    avr_n = sum(1 for c in ent.values() if c not in leaves and c in ABSTRACT_POLICY_CLASSES)
    avr = (avr_n / n_ent) if n_ent else 0.0

    # --- GTS / description / root domain / U ---
    formula_fail = 0
    gts_n = 0
    desc_n = 0
    root_n = 0
    by_cls: dict[str, Counter] = defaultdict(Counter)
    allp: Counter = Counter()
    for c in claims:
        p = c["prop_id"]
        if p in GENERIC_TEXT_PROPS:
            gts_n += 1
        if p == "description":
            desc_n += 1
        if p == "formula" and not _formula_ok(c["value_text"]):
            formula_fail += 1
            gts_n += 1
        dom = props.get(p, {}).get("domain")
        if dom in ROOT_DOMAINS:
            root_n += 1
        cls = ent.get(c["subject_id"])
        by_cls[cls][p] += 1
        allp[p] += 1
    gts = (gts_n / n_claim) if n_claim else 0.0
    desc_rate = (desc_n / n_claim) if n_claim else 0.0
    root_share = (root_n / n_claim) if n_claim else 0.0
    hp = _shannon(allp)
    hc = sum((sum(v.values()) / n_claim) * _shannon(v) for v in by_cls.values()) if n_claim else 0.0
    u = ((hp - hc) / hp) if hp else 0.0

    # --- aliases / orphans ---
    n_alias = conn.execute("SELECT COUNT(*) FROM entity_alias").fetchone()[0]
    n_unres = conn.execute("SELECT COUNT(*) FROM unresolved_alias").fetchone()[0]
    alias_rate = n_alias / (n_alias + n_unres) if (n_alias + n_unres) else 1.0
    orphans = conn.execute(
        """SELECT COUNT(*) FROM entity e WHERE NOT EXISTS (
             SELECT 1 FROM claim c WHERE c.subject_id=e.entity_id OR c.object_id=e.entity_id)"""
    ).fetchone()[0]
    orphan_rate = (orphans / n_ent) if n_ent else 0.0

    # --- cross-doc ---
    ent_docs: dict[str, set[str]] = defaultdict(set)
    for sid, doc in conn.execute(
        "SELECT c.subject_id, p.doc_id FROM claim c JOIN claim_provenance p ON p.claim_id=c.claim_id"
    ):
        ent_docs[sid].add(doc)
    cross_n = sum(1 for docs in ent_docs.values() if len(docs) >= 2)
    cross_rate = (cross_n / n_ent) if n_ent else 0.0

    docs = list(conn.execute("SELECT doc_id, doc_type, topic FROM document"))
    doc_ents: dict[str, set[str]] = defaultdict(set)
    for eid, dset in ent_docs.items():
        for d in dset:
            doc_ents[d].add(eid)
    pair_j: dict[str, float] = {}
    paired: dict[str, float] = {}
    for i, a in enumerate(docs):
        for b in docs[i + 1:]:
            key = f"{a['doc_id']}↔{b['doc_id']}"
            j = round(_jaccard(doc_ents[a["doc_id"]], doc_ents[b["doc_id"]]), 4)
            pair_j[key] = j
            types = {a["doc_type"], b["doc_type"]}
            ta, tb = (a["topic"] or ""), (b["topic"] or "")
            topic_overlap = bool(_topic_tokens(ta) & _topic_tokens(tb)) or (
                len(ta) >= 2 and len(tb) >= 2 and (ta in tb or tb in ta)
            )
            if topic_overlap and types == {"교육자료", "업무매뉴얼"}:
                paired[key] = j
    paired_vals = list(paired.values())
    jaccard_value = {
        "paired": paired,
        "paired_min": min(paired_vals) if paired_vals else 0.0,
        "paired_max": max(paired_vals) if paired_vals else 0.0,
        "all_pairs": pair_j,
        "cross_doc_entities": cross_n,
    }

    # --- LCWA ---
    cov_total = conn.execute("SELECT COUNT(*) FROM coverage_statement").fetchone()[0]
    cov_appr = conn.execute(
        "SELECT COUNT(*) FROM coverage_statement WHERE approved_by IS NOT NULL"
    ).fetchone()[0]
    read_path, readers = _lcwa_read_path(repo)
    lcwa_value = {
        "generated": cov_total,
        "approved": cov_appr,
        "read_path": read_path,
        "readers": readers,
    }

    # --- TSC_typed ---
    tsc = _span_coverage(conn, typed_only=True)

    # --- citation overrun ---
    overrun_rows = conn.execute(
        """SELECT c.claim_id, c.value_text, p.quote
           FROM claim c JOIN claim_provenance p USING(claim_id)
           WHERE c.value_text IS NOT NULL AND p.quote IS NOT NULL
             AND length(c.value_text) > length(p.quote)"""
    ).fetchall()
    overrun_ids = {r["claim_id"] for r in overrun_rows}
    overrun_2x = {
        r["claim_id"] for r in overrun_rows
        if r["quote"] is not None and len(r["value_text"]) > 2 * len(r["quote"])
    }

    # --- unmodeled ---
    unmod = sum(1 for c in claims if c["has_unmodeled_condition"])
    unmod_rate = (unmod / n_claim) if n_claim else 0.0

    return {
        "cr_true": _metric("cr_true", round(cr_true, 4),
                           {"datatype_claims": len(dt_rows), "lexically_invalid": bad_lex}),
        "ontoclean_violations": _metric("ontoclean_violations", len(oc_items),
                                        {"items": oc_items[:50]}),
        "acyclic": _metric("acyclic", acyclic),
        "lir_star": _metric("lir_star", round(lir_star, 4), {
            "definition_id": "R1_structural_reification_primary",
            "lir_raw": round(lir_raw, 4),
            "lir_star_r7_excl_aux_closure": round(lir_r7, 4),
            "lir_star_r2_excl_aux_classes": round(lir_r2, 4),
            "reified_structural": len(reified),
            "primary_entities": len(primary),
            "entities": n_ent,
        }),
        "avr": _metric("avr", round(avr, 4), {"abstract_direct": avr_n, "entities": n_ent}),
        "gts": _metric("gts", round(gts, 4),
                       {"generic_text_claims": gts_n, "formula_fail": formula_fail, "claims": n_claim}),
        "root_domain_share": _metric("root_domain_share", round(root_share, 4),
                                     {"root_domain_claims": root_n, "claims": n_claim}),
        "u_prop_given_class": _metric("u_prop_given_class", round(u, 4)),
        "description_dump_rate": _metric("description_dump_rate", round(desc_rate, 4),
                                         {"description_claims": desc_n, "claims": n_claim}),
        "alias_resolution_rate": _metric("alias_resolution_rate", round(alias_rate, 4),
                                         {"resolved": n_alias, "unresolved": n_unres}),
        "orphan_rate": _metric("orphan_rate", round(orphan_rate, 4),
                               {"orphans": orphans, "entities": n_ent}),
        "cross_doc_entity_rate": _metric("cross_doc_entity_rate", round(cross_rate, 4),
                                         {"cross_doc_entities": cross_n, "entities": n_ent}),
        "cross_doc_jaccard": _metric("cross_doc_jaccard", jaccard_value),
        "lcwa_wiring": _metric("lcwa_wiring", lcwa_value),
        "tsc_typed": _metric("tsc_typed", round(tsc, 4)),
        "citation_overrun": _metric("citation_overrun", len(overrun_ids),
                                    {"overrun_gt_2x": len(overrun_2x)}),
        "unmodeled_condition_rate": _metric("unmodeled_condition_rate", round(unmod_rate, 4),
                                            {"unmodeled": unmod, "claims": n_claim}),
    }


def measure_db(path: Path | str, repo: Path | None = None) -> dict:
    conn = open_ro(path)
    try:
        return measure(conn, repo=repo)
    finally:
        conn.close()


def build(dbs: dict, out_path) -> Path:
    """Measure each system DB and write gate_tierA.json. `dbs` maps system name → db path."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    systems = {}
    for name, db in dbs.items():
        systems[str(name)] = measure_db(db)
    payload = {"systems": systems}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out
