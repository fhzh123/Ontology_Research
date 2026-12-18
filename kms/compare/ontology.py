"""Ontology comparison builder (v1 vs v2 vs ...): class trees, metrics, alignment, coverage, LLM analysis.

Owner: Engineer_7.
Reads source SQLite DBs strictly in read-only URI mode (``?mode=ro``); never writes to
``out/v1_full`` or ``out/v2_full``. Writes ``<out_dir>/ontology.json`` and returns its path.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from kms.config import REPO_ROOT
from kms.llm import get_llm
from kms.v2.upper import ROOT_CLASS_ID as V2_ROOT_CLASS_ID
from kms.v2.upper import UPPER_CATEGORY_IDS, UPPER_CLASS_IDS, UPPER_PROPERTY_IDS

SCHEMA_VERSION = "1.0"
OUTPUT_FILENAME = "ontology.json"


# ───────── Pydantic models for 1-call LLM qualitative analysis ─────────
class QualitativeFinding(BaseModel):
    id: str
    topic: str
    advantage: str
    weakness: str
    evidence_example: str


class QualitativeAnalysis(BaseModel):
    summary: str
    findings: list[QualitativeFinding] = Field(min_length=5, max_length=8)


_ANALYSIS_SYS = """당신은 온톨로지 공학 평가 전문가다.
두 지식관리시스템(예: v1 금융 시드 TBox vs v2 도메인 중립 상위 온톨로지 + 코퍼스 유도 TBox)의
클래스 트리, 구조 지표, 클래스 대응표, 원문 커버리지 데이터를 비교 분석하여 한국어 정성 소견을 작성하라.

규칙:
1. findings는 반드시 5~8개로 작성하고 id는 F1, F2, ... 순으로 붙인다.
2. 각 항목은 topic(주제), advantage(장점), weakness(약점), evidence_example(근거 예시)을 모두 구체적으로 쓴다.
3. 입력 JSON에 실제로 존재하는 클래스명, 속성명, 수치 지표, 문서 ID만 근거 예시로 인용한다(추측·조작 금지).
4. v2 편향이나 v1 편향 없이 양쪽의 트레이드오프(도메인 중립성, 계층 깊이·분기 균형, 빈 클래스·미사용 속성, OntoClean 정합성, 클래스 대응 수렴도, 문서별 커버리지 격차 등)를 균형 있게 평가한다.
5. summary에는 전체 비교를 한두 문장으로 요약한다."""


# ───────── read-only DB helpers ─────────
def _open_ro(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _db_has_data(db_path: Path) -> bool:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    try:
        with closing(_open_ro(db_path)) as conn:
            c_cls = conn.execute("SELECT COUNT(*) FROM onto_class").fetchone()[0]
            c_clm = conn.execute("SELECT COUNT(*) FROM claim").fetchone()[0]
            return c_cls > 0 and c_clm > 0
    except sqlite3.Error:
        return False


def _discover_systems(out_dir: Path) -> dict[str, Path]:
    """Locate default v1 and v2 SQLite DBs relative to out_dir.parent or REPO_ROOT/out."""
    bases: list[Path] = []
    for cand in (out_dir.resolve().parent, REPO_ROOT / "out"):
        if cand not in bases:
            bases.append(cand)

    found: dict[str, Path] = {}
    candidates = {
        "v1": ("v1_full/kms.db", "v1/kms.db"),
        "v2": ("v2_full/kms.db", "v2/kms.db"),
    }
    for sys_id, rels in candidates.items():
        for base in bases:
            for rel in rels:
                p = base / rel
                if _db_has_data(p):
                    found[sys_id] = p
                    break
            if sys_id in found:
                break
    if not found:
        searched = ", ".join(str(b) for b in bases)
        raise FileNotFoundError(f"No populated KMS databases found under: {searched}")
    return found


def _default_label(sys_id: str, is_upper_based: bool) -> str:
    if sys_id == "v1":
        return "v1 (금융 시드)"
    if sys_id == "v2":
        return "v2 (상위 온톨로지)" if is_upper_based else "v2"
    return f"{sys_id} (상위 온톨로지)" if is_upper_based else sys_id


# ───────── per-system ontology inspection ─────────
def _classify_origin(raw_origin: str | None, item_id: str, *, is_upper_based: bool, upper_ids: frozenset[str]) -> str:
    if raw_origin == "induced":
        return "induced"
    if is_upper_based and item_id in upper_ids:
        return "upper"
    return "seed"


def _compute_depths(parent_of: dict[str, str | None]) -> dict[str, int]:
    depths: dict[str, int] = {}
    for cid in parent_of:
        seen: set[str] = set()
        cur: str | None = cid
        d = 0
        while cur and cur not in seen:
            seen.add(cur)
            p = parent_of.get(cur)
            if not p or p not in parent_of:
                break
            d += 1
            cur = p
        depths[cid] = d
    return depths


def _find_ontoclean_violations(
    parent_of: dict[str, str | None],
    rigidity_of: dict[str, str],
) -> list[str]:
    violations: list[str] = []
    for cid in sorted(parent_of):
        if rigidity_of.get(cid) != "rigid":
            continue
        seen: set[str] = {cid}
        cur = parent_of.get(cid)
        while cur and cur not in seen:
            seen.add(cur)
            if rigidity_of.get(cur) == "anti-rigid":
                violations.append(f"{cid} ⊂ {cur}")
                break
            cur = parent_of.get(cur)
    return violations


def _inspect_system(sys_id: str, db_path: Path, label: str | None = None) -> dict[str, Any]:
    with closing(_open_ro(db_path)) as conn:
        cls_rows = conn.execute(
            "SELECT class_id, label_ko, parent_id, definition, rigidity, origin FROM onto_class ORDER BY class_id"
        ).fetchall()
        prop_rows = conn.execute(
            "SELECT prop_id, label_ko, kind, domain, range, transitive, functional, definition, origin "
            "FROM onto_property ORDER BY prop_id"
        ).fetchall()
        ent_counts = Counter(
            {
                r["class_id"]: r["cnt"]
                for r in conn.execute("SELECT class_id, COUNT(*) AS cnt FROM entity GROUP BY class_id")
            }
        )
        claim_counts = Counter(
            {
                r["class_id"]: r["cnt"]
                for r in conn.execute(
                    """SELECT class_id, COUNT(DISTINCT claim_id) AS cnt FROM (
                           SELECT e.class_id, c.claim_id FROM claim c JOIN entity e ON e.entity_id = c.subject_id
                           UNION ALL
                           SELECT e.class_id, c.claim_id FROM claim c JOIN entity e ON e.entity_id = c.object_id
                           WHERE c.object_id IS NOT NULL
                       ) GROUP BY class_id"""
                )
            }
        )
        prop_usage = Counter(
            {
                r["prop_id"]: r["cnt"]
                for r in conn.execute("SELECT prop_id, COUNT(*) AS cnt FROM claim GROUP BY prop_id")
            }
        )
        total_entities = conn.execute("SELECT COUNT(*) FROM entity").fetchone()[0]
        total_claims = conn.execute("SELECT COUNT(*) FROM claim").fetchone()[0]

        domain_hint = ""
        approval = ""
        try:
            tbox_run = conn.execute(
                "SELECT stats_json FROM pipeline_run WHERE stage='tbox' AND status='OK' ORDER BY run_id DESC LIMIT 1"
            ).fetchone()
            if tbox_run and tbox_run["stats_json"]:
                st = json.loads(tbox_run["stats_json"])
                domain_hint = str(st.get("domain_hint") or "")
                approval = str(st.get("approval") or "")
        except (sqlite3.Error, ValueError):
            pass

    parent_of = {r["class_id"]: r["parent_id"] for r in cls_rows}
    rigidity_of = {r["class_id"]: r["rigidity"] for r in cls_rows}
    roots = sorted(cid for cid, pid in parent_of.items() if pid is None or pid not in parent_of)
    root_class_id = roots[0] if roots else ""
    is_upper_based = V2_ROOT_CLASS_ID in parent_of and parent_of.get(V2_ROOT_CLASS_ID) is None

    depths = _compute_depths(parent_of)
    children_map: dict[str, list[str]] = {cid: [] for cid in parent_of}
    for cid, pid in sorted(parent_of.items()):
        if pid and pid in children_map and pid != cid:
            children_map[pid].append(cid)

    # Entities including subclasses
    ent_incl: Counter[str] = Counter()
    for cid, cnt in ent_counts.items():
        seen: set[str] = set()
        cur: str | None = cid
        while cur and cur not in seen and cur in parent_of:
            seen.add(cur)
            ent_incl[cur] += cnt
            cur = parent_of.get(cur)

    # Flat classes list & origin tallies
    origin_counts = {"seed": 0, "upper": 0, "induced": 0}
    classes_by_id: dict[str, dict[str, Any]] = {}
    for r in cls_rows:
        cid = r["class_id"]
        orig = _classify_origin(r["origin"], cid, is_upper_based=is_upper_based, upper_ids=UPPER_CLASS_IDS)
        origin_counts[orig] += 1
        classes_by_id[cid] = {
            "class_id": cid,
            "label_ko": r["label_ko"],
            "parent_id": r["parent_id"],
            "depth": depths[cid],
            "rigidity": r["rigidity"],
            "origin": orig,
            "definition": r["definition"] or "",
            "entity_count": int(ent_counts.get(cid, 0)),
            "entity_count_incl_subclasses": int(ent_incl.get(cid, 0)),
            "claim_count": int(claim_counts.get(cid, 0)),
            "children": children_map[cid],
        }
    classes_flat = sorted(classes_by_id.values(), key=lambda x: (x["depth"], x["class_id"]))

    def _build_tree(cid: str, visited: set[str]) -> dict[str, Any]:
        c = classes_by_id[cid]
        visited.add(cid)
        kids = [
            _build_tree(ch, visited)
            for ch in c["children"]
            if ch not in visited
        ]
        return {
            "class_id": c["class_id"],
            "label_ko": c["label_ko"],
            "origin": c["origin"],
            "rigidity": c["rigidity"],
            "entity_count": c["entity_count"],
            "entity_count_incl_subclasses": c["entity_count_incl_subclasses"],
            "claim_count": c["claim_count"],
            "children": kids,
        }

    visited_tree: set[str] = set()
    class_tree = [_build_tree(r, visited_tree) for r in roots if r not in visited_tree]

    # Properties list
    properties: list[dict[str, Any]] = []
    for r in prop_rows:
        pid = r["prop_id"]
        orig = _classify_origin(r["origin"], pid, is_upper_based=is_upper_based, upper_ids=UPPER_PROPERTY_IDS)
        properties.append({
            "prop_id": pid,
            "label_ko": r["label_ko"],
            "kind": r["kind"],
            "domain": r["domain"],
            "range": r["range"],
            "functional": bool(r["functional"]),
            "transitive": bool(r["transitive"]),
            "origin": orig,
            "definition": r["definition"] or "",
            "usage_count": int(prop_usage.get(pid, 0)),
        })

    # Structural metrics
    n_cls = len(classes_flat)
    n_props = len(properties)
    obj_props = sum(1 for p in properties if p["kind"] == "object")
    dt_props = sum(1 for p in properties if p["kind"] == "datatype")
    sub_rels = sum(1 for c in classes_flat if c["parent_id"])
    max_depth = max((c["depth"] for c in classes_flat), default=0)
    non_leaves = [c for c in classes_flat if c["children"]]
    avg_branch = round(sum(len(c["children"]) for c in non_leaves) / len(non_leaves), 3) if non_leaves else 0.0
    empty_cls = sum(1 for c in classes_flat if c["entity_count"] == 0)
    unused_props = sum(1 for p in properties if p["usage_count"] == 0)
    oc_items = _find_ontoclean_violations(parent_of, rigidity_of)

    metrics = {
        "class_count": n_cls,
        "origin_counts": origin_counts,
        "property_count": n_props,
        "object_property_count": obj_props,
        "datatype_property_count": dt_props,
        "entity_count": int(total_entities),
        "claim_count": int(total_claims),
        "max_depth": int(max_depth),
        "avg_branching_factor": avg_branch,
        "empty_class_count": empty_cls,
        "empty_class_ratio": round(empty_cls / n_cls, 3) if n_cls else 0.0,
        "unused_property_count": unused_props,
        "unused_property_ratio": round(unused_props / n_props, 3) if n_props else 0.0,
        "ontoclean_violations": len(oc_items),
        "ontoclean_violation_items": oc_items,
        "relationship_richness": round(obj_props / (sub_rels + obj_props), 3) if (sub_rels + obj_props) else 0.0,
        "inheritance_richness": round(sub_rels / n_cls, 3) if n_cls else 0.0,
        "attribute_richness": round(dt_props / n_cls, 3) if n_cls else 0.0,
    }

    return {
        "label": label or _default_label(sys_id, is_upper_based),
        "db_path": str(db_path),
        "domain_hint": domain_hint,
        "approval": approval,
        "root_class_id": root_class_id,
        "metrics": metrics,
        "classes": classes_flat,
        "class_tree": class_tree,
        "properties": properties,
    }


# ───────── span-based alignment & content coverage ─────────
def _load_spans(db_path: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Load claim provenance spans (with subject class) and document title map."""
    with closing(_open_ro(db_path)) as conn:
        docs = {
            r["doc_id"]: r["title"]
            for r in conn.execute("SELECT doc_id, title FROM document ORDER BY doc_id")
        }
        rows = conn.execute(
            """SELECT cp.claim_id, cp.chunk_id, cp.doc_id, cp.span_start, cp.span_end, cp.quote,
                      e.class_id AS subject_class
               FROM claim_provenance cp
               JOIN claim cl ON cl.claim_id = cp.claim_id
               JOIN entity e ON e.entity_id = cl.subject_id
               ORDER BY cp.chunk_id, cp.span_start, cp.claim_id"""
        ).fetchall()
        spans = [dict(r) for r in rows]
    return spans, docs


def _spans_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    s0_a, s1_a = a["span_start"], a["span_end"]
    s0_b, s1_b = b["span_start"], b["span_end"]
    if s1_a > s0_a and s1_b > s0_b:
        return s0_a < s1_b and s0_b < s1_a
    qa = " ".join((a["quote"] or "").split())
    qb = " ".join((b["quote"] or "").split())
    return bool(qa and qb and (qa in qb or qb in qa))


def _upper_category_for(class_id: str, classes_list: list[dict[str, Any]]) -> str:
    parent_of = {c["class_id"]: c["parent_id"] for c in classes_list}
    roots = {c["class_id"] for c in classes_list if not c["parent_id"]}
    if class_id in roots:
        return class_id
    cur: str | None = class_id
    seen: set[str] = set()
    last_non_root = class_id
    while cur and cur not in seen:
        seen.add(cur)
        if cur in UPPER_CATEGORY_IDS:
            return cur
        p = parent_of.get(cur)
        if not p or p in roots:
            return cur
        last_non_root = cur
        cur = p
    return last_non_root


def _compute_alignment_and_coverage(
    src_id: str,
    tgt_id: str,
    system_order: list[str],
    systems: dict[str, dict[str, Any]],
    spans_by_sys: dict[str, list[dict[str, Any]]],
    doc_titles: dict[str, str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    src_sys = systems[src_id]
    tgt_sys = systems[tgt_id]
    src_spans = spans_by_sys[src_id]
    tgt_spans = spans_by_sys[tgt_id]
    src_by_chunk: dict[str, list[dict[str, Any]]] = {}
    tgt_by_chunk: dict[str, list[dict[str, Any]]] = {}
    for s in src_spans:
        src_by_chunk.setdefault(s["chunk_id"], []).append(s)
    for t in tgt_spans:
        tgt_by_chunk.setdefault(t["chunk_id"], []).append(t)

    src_chunks = set(src_by_chunk)
    tgt_chunks = set(tgt_by_chunk)
    common_chunks = src_chunks & tgt_chunks

    # Compute overlapping span & claim pairs
    matched_claim_pairs: set[tuple[str, str, str, str]] = set()  # (src_claim, src_cls, tgt_claim, tgt_cls)
    covered_src_claims: set[str] = set()
    covered_tgt_claims: set[str] = set()
    covered_src_span_idx: set[tuple[str, str, int, int, str]] = set()
    covered_tgt_span_idx: set[tuple[str, str, int, int, str]] = set()

    def _skey(s: dict[str, Any]) -> tuple[str, str, int, int, str]:
        return (s["claim_id"], s["chunk_id"], s["span_start"], s["span_end"], s["quote"])

    for ch in common_chunks:
        a_list = src_by_chunk[ch]
        b_list = tgt_by_chunk[ch]
        for a in a_list:
            for b in b_list:
                if _spans_overlap(a, b):
                    covered_src_claims.add(a["claim_id"])
                    covered_tgt_claims.add(b["claim_id"])
                    covered_src_span_idx.add(_skey(a))
                    covered_tgt_span_idx.add(_skey(b))
                    matched_claim_pairs.add((a["claim_id"], a["subject_class"], b["claim_id"], b["subject_class"]))

    # ── Alignment: source_class -> top 3 target_class ──
    src_meta = {c["class_id"]: c for c in src_sys["classes"]}
    tgt_meta = {c["class_id"]: c for c in tgt_sys["classes"]}
    tgt_upper_cache = {c["class_id"]: _upper_category_for(c["class_id"], tgt_sys["classes"]) for c in tgt_sys["classes"]}

    src_claims_by_cls: dict[str, set[str]] = {}
    for s in src_spans:
        src_claims_by_cls.setdefault(s["subject_class"], set()).add(s["claim_id"])

    matched_src_claims_by_cls: dict[str, set[str]] = {}
    pair_counts_by_cls: dict[str, Counter[str]] = {}
    for s_clm, s_cls, _t_clm, t_cls in matched_claim_pairs:
        matched_src_claims_by_cls.setdefault(s_cls, set()).add(s_clm)
        pair_counts_by_cls.setdefault(s_cls, Counter())[t_cls] += 1

    by_source_class: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for s_cls, all_clms in src_claims_by_cls.items():
        m_clms = matched_src_claims_by_cls.get(s_cls, set())
        counter = pair_counts_by_cls.get(s_cls, Counter())
        total_pairs = sum(counter.values())
        top3 = []
        for t_cls, cnt in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:3]:
            ratio = round(cnt / total_pairs, 3) if total_pairs else 0.0
            top3.append({
                "target_class": t_cls,
                "target_label_ko": tgt_meta.get(t_cls, {}).get("label_ko", t_cls),
                "target_upper": tgt_upper_cache.get(t_cls, ""),
                "pair_count": cnt,
                "ratio": ratio,
            })
            links.append({
                "source": s_cls,
                "source_label_ko": src_meta.get(s_cls, {}).get("label_ko", s_cls),
                "target": t_cls,
                "target_label_ko": tgt_meta.get(t_cls, {}).get("label_ko", t_cls),
                "value": cnt,
                "ratio": ratio,
            })
        by_source_class.append({
            "source_class": s_cls,
            "source_label_ko": src_meta.get(s_cls, {}).get("label_ko", s_cls),
            "source_origin": src_meta.get(s_cls, {}).get("origin", "seed"),
            "total_claims": len(all_clms),
            "matched_claims": len(m_clms),
            "top_targets": top3,
        })

    by_source_class.sort(key=lambda x: (-x["matched_claims"], -x["total_claims"], x["source_class"]))
    links.sort(key=lambda x: (-x["value"], x["source"], x["target"]))

    all_src_claims = {s["claim_id"] for s in src_spans}
    all_tgt_claims = {t["claim_id"] for t in tgt_spans}

    alignment = {
        "source_system": src_id,
        "target_system": tgt_id,
        "summary": {
            "total_source_claims": len(all_src_claims),
            "matched_source_claims": len(covered_src_claims),
            "total_overlap_pairs": len(matched_claim_pairs),
            "aligned_source_classes": sum(1 for row in by_source_class if row["matched_claims"] > 0),
        },
        "by_source_class": by_source_class,
        "links": links,
    }

    # ── Coverage: overall + per-document ──
    src_common_claims = {s["claim_id"] for s in src_spans if s["chunk_id"] in common_chunks}
    tgt_common_claims = {t["claim_id"] for t in tgt_spans if t["chunk_id"] in common_chunks}

    def _dir_stats(
        s_sys_id: str,
        t_sys_id: str,
        all_clms: set[str],
        cov_clms: set[str],
        all_sp: list[dict[str, Any]],
        cov_sp: set[tuple[str, str, int, int, str]],
        common_clms: set[str],
    ) -> dict[str, Any]:
        tot_c = len(all_clms)
        cov_c = len(cov_clms)
        tot_s = len(all_sp)
        cov_s = len(cov_sp)
        com_tot = len(common_clms)
        com_cov = len(cov_clms & common_clms)
        return {
            "source_system": s_sys_id,
            "target_system": t_sys_id,
            "covered_claims": cov_c,
            "total_claims": tot_c,
            "claim_ratio": round(cov_c / tot_c, 3) if tot_c else 0.0,
            "covered_spans": cov_s,
            "total_spans": tot_s,
            "span_ratio": round(cov_s / tot_s, 3) if tot_s else 0.0,
            "common_chunk_covered_claims": com_cov,
            "common_chunk_total_claims": com_tot,
            "common_chunk_claim_ratio": round(com_cov / com_tot, 3) if com_tot else 0.0,
        }

    dir_fwd = f"{src_id}->{tgt_id}"
    dir_rev = f"{tgt_id}->{src_id}"

    all_doc_ids = sorted(
        set(doc_titles) | {s["doc_id"] for sp in spans_by_sys.values() for s in sp}
    )
    spans_by_sys_doc: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for sid in system_order:
        by_d: dict[str, list[dict[str, Any]]] = {}
        for sp in spans_by_sys[sid]:
            by_d.setdefault(sp["doc_id"], []).append(sp)
        spans_by_sys_doc[sid] = by_d

    by_document: list[dict[str, Any]] = []
    for doc_id in all_doc_ids:
        ds = spans_by_sys_doc[src_id].get(doc_id, [])
        dt = spans_by_sys_doc[tgt_id].get(doc_id, [])
        ds_clms = {x["claim_id"] for x in ds}
        dt_clms = {x["claim_id"] for x in dt}
        ds_cov_clms = ds_clms & covered_src_claims
        dt_cov_clms = dt_clms & covered_tgt_claims
        ds_cov_sp = sum(1 for x in ds if _skey(x) in covered_src_span_idx)
        dt_cov_sp = sum(1 for x in dt if _skey(x) in covered_tgt_span_idx)
        doc_sys_stats = {}
        for sid in system_order:
            sp_list = spans_by_sys_doc[sid].get(doc_id, [])
            doc_sys_stats[sid] = {"claims": len({x["claim_id"] for x in sp_list}), "spans": len(sp_list)}
        by_document.append({
            "doc_id": doc_id,
            "title": doc_titles.get(doc_id, doc_id),
            "systems": doc_sys_stats,
            "pairs": {
                dir_fwd: {
                    "covered_claims": len(ds_cov_clms),
                    "total_claims": len(ds_clms),
                    "claim_ratio": round(len(ds_cov_clms) / len(ds_clms), 3) if ds_clms else 0.0,
                    "covered_spans": ds_cov_sp,
                    "total_spans": len(ds),
                    "span_ratio": round(ds_cov_sp / len(ds), 3) if ds else 0.0,
                },
                dir_rev: {
                    "covered_claims": len(dt_cov_clms),
                    "total_claims": len(dt_clms),
                    "claim_ratio": round(len(dt_cov_clms) / len(dt_clms), 3) if dt_clms else 0.0,
                    "covered_spans": dt_cov_sp,
                    "total_spans": len(dt),
                    "span_ratio": round(dt_cov_sp / len(dt), 3) if dt else 0.0,
                },
            },
        })

    coverage = {
        "primary_pair": [src_id, tgt_id],
        "overall": {
            dir_fwd: _dir_stats(
                src_id, tgt_id, all_src_claims, covered_src_claims, src_spans, covered_src_span_idx, src_common_claims
            ),
            dir_rev: _dir_stats(
                tgt_id, src_id, all_tgt_claims, covered_tgt_claims, tgt_spans, covered_tgt_span_idx, tgt_common_claims
            ),
        },
        "chunk_overlap": {
            "shared_chunks": len(common_chunks),
            "source_only_chunks": len(src_chunks - tgt_chunks),
            "target_only_chunks": len(tgt_chunks - src_chunks),
        },
        "by_document": by_document,
    }
    return alignment, coverage


# ───────── qualitative analysis (1 cached LLM call + deterministic fallback) ─────────
def _fallback_analysis(
    system_order: list[str],
    systems: dict[str, dict[str, Any]],
    alignment: dict[str, Any] | None,
    coverage: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministic 5-finding analysis derived strictly from computed metrics when offline/unavailable."""
    s1_id = system_order[0]
    s2_id = system_order[1] if len(system_order) > 1 else system_order[0]
    m1 = systems[s1_id]["metrics"]
    m2 = systems[s2_id]["metrics"]

    top_align = (alignment or {}).get("by_source_class", [])[:2]
    align_ex = ", ".join(
        f"{a['source_class']}→{a['top_targets'][0]['target_class']}({a['top_targets'][0]['ratio']*100:.1f}%)"
        for a in top_align
        if a.get("top_targets")
    ) or "공통 원문 구간 매핑 데이터 없음"

    fwd_key = f"{s1_id}->{s2_id}"
    rev_key = f"{s2_id}->{s1_id}"
    fwd = (coverage or {}).get("overall", {}).get(fwd_key, {})
    rev = (coverage or {}).get("overall", {}).get(rev_key, {})

    findings = [
        {
            "id": "F1",
            "topic": "도메인 중립성과 클래스 구성 규모",
            "advantage": (
                f"{s2_id}는 상위 온톨로지({m2['origin_counts']['upper']}개) 위에 도메인 클래스 "
                f"{m2['origin_counts']['induced']}개를 유도해 총 {m2['class_count']}개로 간결하게 구성합니다."
            ),
            "weakness": (
                f"{s1_id}는 금융 시드({m1['origin_counts']['seed']}개) 포함 총 {m1['class_count']}개로 "
                "초기 도메인 정밀도는 높지만 타 도메인 이식 시 시드 재작성이 필요합니다."
            ),
            "evidence_example": (
                f"{s1_id}: {m1['class_count']}클래스(seed={m1['origin_counts']['seed']}, induced={m1['origin_counts']['induced']}) "
                f"vs {s2_id}: {m2['class_count']}클래스(upper={m2['origin_counts']['upper']}, induced={m2['origin_counts']['induced']})."
            ),
        },
        {
            "id": "F2",
            "topic": "계층 깊이 및 분기 균형",
            "advantage": (
                f"두 온톨로지 모두 과도한 수직 중첩 없이 최대 깊이 {m1['max_depth']}({s1_id}) / "
                f"{m2['max_depth']}({s2_id}) 수준으로 탐색 가능한 트리를 유지합니다."
            ),
            "weakness": (
                f"평균 분기수가 {m1['avg_branching_factor']}({s1_id}) vs {m2['avg_branching_factor']}({s2_id})로 "
                "차이가 있으며, 상위 추상 노드 집중 시 특정 카테고리에 하위 클래스가 몰릴 수 있습니다."
            ),
            "evidence_example": (
                f"최대 깊이 {m1['max_depth']} vs {m2['max_depth']}, 평균 분기수 {m1['avg_branching_factor']} vs {m2['avg_branching_factor']}."
            ),
        },
        {
            "id": "F3",
            "topic": "클래스 채움률 및 속성 활용도",
            "advantage": (
                f"미사용 속성 비율은 {s1_id} {m1['unused_property_ratio']*100:.1f}%, "
                f"{s2_id} {m2['unused_property_ratio']*100:.1f}%로 핵심 속성이 실제 추출에 활용되고 있습니다."
            ),
            "weakness": (
                f"인스턴스 없는 빈 클래스 비율이 {s1_id} {m1['empty_class_ratio']*100:.1f}%({m1['empty_class_count']}개), "
                f"{s2_id} {m2['empty_class_ratio']*100:.1f}%({m2['empty_class_count']}개)로 추상 클래스·미출현 클래스 관리가 필요합니다."
            ),
            "evidence_example": (
                f"속성 수 {m1['property_count']}(미사용 {m1['unused_property_count']}) vs "
                f"{m2['property_count']}(미사용 {m2['unused_property_count']}); OntoClean 위반 {m1['ontoclean_violations']} vs {m2['ontoclean_violations']}건."
            ),
        },
        {
            "id": "F4",
            "topic": "v1↔v2 클래스 대응 수렴도",
            "advantage": "동일 원문 스팬 기준으로 핵심 도메인 개념들이 일관된 대상 클래스로 매핑되는 경향을 보입니다.",
            "weakness": "세분화된 v1 시드 클래스가 v2에서 상위 카테고리 기반 클래스로 재분류되며 1:N 분산이 발생할 수 있습니다.",
            "evidence_example": f"상위 클래스 대응 예시: {align_ex}.",
        },
        {
            "id": "F5",
            "topic": "원문 구간 커버리지 균형",
            "advantage": (
                f"공통 청크 기준 클레임 커버리지가 {fwd_key} {fwd.get('common_chunk_claim_ratio', 0)*100:.1f}%, "
                f"{rev_key} {rev.get('common_chunk_claim_ratio', 0)*100:.1f}%로 핵심 원문 사실이 양쪽에서 포착됩니다."
            ),
            "weakness": (
                f"전체 코퍼스 기준 커버리지는 {fwd_key} {fwd.get('claim_ratio', 0)*100:.1f}%, "
                f"{rev_key} {rev.get('claim_ratio', 0)*100:.1f}%로 문서별·샘플링 범위에 따른 미포착 구간 점검이 필요합니다."
            ),
            "evidence_example": (
                f"{fwd_key}: {fwd.get('covered_claims', 0)}/{fwd.get('total_claims', 0)} 클레임, "
                f"{rev_key}: {rev.get('covered_claims', 0)}/{rev.get('total_claims', 0)} 클레임."
            ),
        },
    ]
    return {
        "source": "fallback",
        "model": "rule-fallback",
        "summary": (
            f"{s1_id}({m1['class_count']}클래스·{m1['claim_count']}클레임)와 "
            f"{s2_id}({m2['class_count']}클래스·{m2['claim_count']}클레임)의 구조·대응·커버리지 자동 요약입니다."
        ),
        "findings": findings,
    }


def _build_llm_digest(
    system_order: list[str],
    systems: dict[str, dict[str, Any]],
    alignment: dict[str, Any] | None,
    coverage: dict[str, Any] | None,
) -> dict[str, Any]:
    digest_sys = {}
    for sid in system_order:
        s = systems[sid]
        digest_sys[sid] = {
            "label": s["label"],
            "domain_hint": s["domain_hint"],
            "approval": s["approval"],
            "metrics": s["metrics"],
            "classes": [
                (c["class_id"], c["label_ko"], c["parent_id"], c["origin"], c["rigidity"], c["entity_count"], c["claim_count"])
                for c in s["classes"]
            ],
            "properties": [
                (p["prop_id"], p["label_ko"], p["kind"], p["domain"], p["range"], p["origin"], p["usage_count"])
                for p in s["properties"]
            ],
        }
    return {
        "systems": digest_sys,
        "alignment_top15": (alignment or {}).get("by_source_class", [])[:15],
        "alignment_summary": (alignment or {}).get("summary"),
        "coverage_overall": (coverage or {}).get("overall"),
        "coverage_chunk_overlap": (coverage or {}).get("chunk_overlap"),
        "coverage_by_document": (coverage or {}).get("by_document"),
    }


def _generate_analysis(
    system_order: list[str],
    systems: dict[str, dict[str, Any]],
    alignment: dict[str, Any] | None,
    coverage: dict[str, Any] | None,
    *,
    use_llm: bool = True,
) -> dict[str, Any]:
    if not use_llm:
        return _fallback_analysis(system_order, systems, alignment, coverage)
    llm = get_llm()
    if getattr(llm, "offline", False):
        return _fallback_analysis(system_order, systems, alignment, coverage)
    digest = _build_llm_digest(system_order, systems, alignment, coverage)
    user = "두 시스템 온톨로지 비교 데이터:\n" + json.dumps(digest, ensure_ascii=False)
    try:
        res = llm.complete_json(_ANALYSIS_SYS, user, QualitativeAnalysis)
        return {
            "source": "llm",
            "model": getattr(getattr(llm, "s", None), "model", "llm"),
            "summary": res.summary.strip(),
            "findings": [f.model_dump() for f in res.findings],
        }
    except Exception:
        return _fallback_analysis(system_order, systems, alignment, coverage)


# ───────── main entry points ─────────
def compare_ontologies(
    system_dbs: dict[str, Path | str],
    *,
    labels: dict[str, str] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Compare ontologies across systems (2+ systems supported; keys dynamic)."""
    if not system_dbs:
        raise ValueError("system_dbs must contain at least one system")

    system_order = list(system_dbs.keys())
    labels = labels or {}
    systems: dict[str, dict[str, Any]] = {}
    spans_by_sys: dict[str, list[dict[str, Any]]] = {}
    doc_titles: dict[str, str] = {}

    for sid in system_order:
        db_path = Path(system_dbs[sid])
        systems[sid] = _inspect_system(sid, db_path, label=labels.get(sid))
        spans, docs = _load_spans(db_path)
        spans_by_sys[sid] = spans
        for did, title in docs.items():
            doc_titles.setdefault(did, title)

    alignment: dict[str, Any] | None = None
    coverage: dict[str, Any] | None = None
    if len(system_order) >= 2:
        src_id = "v1" if "v1" in systems else system_order[0]
        tgt_id = "v2" if "v2" in systems and src_id != "v2" else next(s for s in system_order if s != src_id)
        alignment, coverage = _compute_alignment_and_coverage(
            src_id,
            tgt_id,
            system_order,
            systems,
            spans_by_sys,
            doc_titles,
        )

    analysis = _generate_analysis(system_order, systems, alignment, coverage, use_llm=use_llm)

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "system_order": system_order,
        "systems": systems,
        "alignment": alignment,
        "coverage": coverage,
        "analysis": analysis,
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def build(
    out_dir: Path | str,
    *,
    systems: dict[str, Path | str] | None = None,
    labels: dict[str, str] | None = None,
    use_llm: bool = True,
) -> Path:
    """Build ``<out_dir>/ontology.json`` and return the written Path."""
    out_path = Path(out_dir)
    resolved = {k: Path(v) for k, v in systems.items()} if systems is not None else _discover_systems(out_path)
    report = compare_ontologies(resolved, labels=labels, use_llm=use_llm)
    target = out_path / OUTPUT_FILENAME
    _write_json_atomic(target, report)
    return target
