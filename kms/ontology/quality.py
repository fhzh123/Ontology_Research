"""Ontology/KB quality report: OntoQA metrics, OOPS!-style pitfalls, OntoClean check, pySHACL, provenance rate.

Returns a JSON-serialisable dict consumed by the visualiser. Owner: Engineer_1.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter

from rdflib import Graph

from kms.ontology.export import build_abox, build_ontology, build_shapes

_CAMEL = re.compile(r"^[A-Z][A-Za-z0-9]*$")
_LCAMEL = re.compile(r"^[a-z][A-Za-z0-9]*$")


def _q(conn, sql, *a):
    return conn.execute(sql, a).fetchall()


def _ontoqa(conn) -> dict:
    classes = _q(conn, "SELECT class_id,parent_id FROM onto_class")
    props = _q(conn, "SELECT prop_id,kind FROM onto_property")
    n_cls = len(classes)
    sub = sum(1 for _, p in classes if p)
    obj_props = sum(1 for _, k in props if k == "object")
    dt_props = sum(1 for _, k in props if k == "datatype")
    ent_by_cls = Counter(c for (c,) in _q(conn, "SELECT class_id FROM entity"))
    parent = dict(classes)

    def lineage(c):
        out = [c]
        while parent.get(out[-1]):
            out.append(parent[out[-1]])
        return out
    with_desc = Counter()
    for c, n in ent_by_cls.items():
        for a in lineage(c):
            with_desc[a] += n
    n_ent = sum(ent_by_cls.values())
    used_props = Counter(p for (p,) in _q(conn, "SELECT prop_id FROM claim"))
    return {
        "classes": n_cls, "properties": len(props), "object_properties": obj_props, "datatype_properties": dt_props,
        "subclass_relations": sub,
        # OntoQA: RR = P / (SC + P) ; IR = SC / C ; attribute richness = A / C
        "relationship_richness": round(obj_props / (sub + obj_props), 3) if (sub + obj_props) else 0.0,
        "inheritance_richness": round(sub / n_cls, 3) if n_cls else 0.0,
        "attribute_richness": round(dt_props / n_cls, 3) if n_cls else 0.0,
        "entities": n_ent,
        "class_population": round(sum(1 for c, _ in classes if ent_by_cls.get(c)) / n_cls, 3) if n_cls else 0.0,
        "instances_per_class": {c: ent_by_cls.get(c, 0) for c, _ in sorted(classes)},
        "instances_incl_subclasses": {c: with_desc.get(c, 0) for c, _ in sorted(classes)},
        "claims_per_property": dict(sorted(used_props.items(), key=lambda kv: -kv[1])),
    }


def _pitfalls(conn) -> list[dict]:
    out = []

    def add(code, title, severity, items):
        out.append({"code": code, "title": title, "severity": severity, "count": len(items), "items": items[:50]})
    classes = _q(conn, "SELECT class_id,label_ko,parent_id,definition FROM onto_class")
    props = _q(conn, "SELECT prop_id,label_ko,kind,domain,range,definition FROM onto_property")
    ids = {c[0] for c in classes}
    referenced = {c[2] for c in classes if c[2]} | {p[3] for p in props if p[3]} | {p[4] for p in props if p[2] == "object"}
    add("P04", "고아 클래스(상위/하위/속성 연결 없음)", "important",
        [c[0] for c in classes if c[2] is None and c[0] not in referenced and len(classes) > 1])
    add("P08", "라벨 또는 정의 누락 클래스/속성", "minor",
        [c[0] for c in classes if not c[1] or not c[3]] + [p[0] for p in props if not p[1] or not p[5]])
    add("P11", "domain 또는 range 누락 속성", "important", [p[0] for p in props if not p[3] or not p[4]])
    add("P22", "명명규칙 위반(클래스 CamelCase / 속성 camelCase)", "minor",
        [c[0] for c in classes if not _CAMEL.match(c[0])] + [p[0] for p in props if not _LCAMEL.match(p[0])])
    add("P05", "정의되지 않은 부모/domain/range 참조", "critical",
        [c[0] for c in classes if c[2] and c[2] not in ids] +
        [p[0] for p in props if (p[3] and p[3] not in ids) or (p[2] == "object" and p[4] not in ids)])
    cyc = []
    parent = {c[0]: c[2] for c in classes}
    for c in parent:
        seen, cur = {c}, parent.get(c)
        while cur:
            if cur in seen:
                cyc.append(c); break
            seen.add(cur); cur = parent.get(cur)
    add("P06", "클래스 계층 사이클", "critical", cyc)
    used = {p for (p,) in _q(conn, "SELECT DISTINCT prop_id FROM claim")}
    add("P13x", "클레임에서 한 번도 쓰이지 않은 속성(미사용)", "minor", [p[0] for p in props if p[0] not in used])
    ent_cls = {c for (c,) in _q(conn, "SELECT DISTINCT class_id FROM entity")}
    add("P14x", "인스턴스가 없는 클래스", "minor", [c[0] for c in classes if c[0] not in ent_cls])
    # OntoClean: rigid class must not be subsumed by an anti-rigid class
    rig = dict(_q(conn, "SELECT class_id,rigidity FROM onto_class"))
    add("OC1", "OntoClean: rigid 클래스가 anti-rigid 클래스의 하위(금지)", "critical",
        [f"{c[0]} ⊂ {c[2]}" for c in classes if c[2] and rig.get(c[0]) == "rigid" and rig.get(c[2]) == "anti-rigid"])
    return out


def _shacl(conn) -> dict:
    try:
        from pyshacl import validate
    except ImportError:  # pragma: no cover
        return {"available": False}
    data = Graph()
    for g in (build_ontology(conn), build_abox(conn)):
        data += g
    conforms, rg, _txt = validate(data, shacl_graph=build_shapes(), inference="none", advanced=True, abort_on_first=False)
    from rdflib.namespace import SH
    results = []
    sev = Counter()
    for r in rg.subjects(SH.resultSeverity, None):
        s = str(rg.value(r, SH.resultSeverity)).rsplit("#", 1)[-1]
        sev[s] += 1
        if len(results) < 40:
            results.append({"severity": s, "focus": str(rg.value(r, SH.focusNode)),
                            "path": str(rg.value(r, SH.resultPath) or ""), "message": str(rg.value(r, SH.resultMessage) or "")})
    return {"available": True, "conforms": bool(conforms), "violations": sev.get("Violation", 0),
            "warnings": sev.get("Warning", 0), "results": results}


def _provenance(conn) -> dict:
    n = _q(conn, "SELECT COUNT(*) FROM claim")[0][0]
    with_src = _q(conn, "SELECT COUNT(DISTINCT c.claim_id) FROM claim c JOIN claim_provenance p USING(claim_id)")[0][0]
    verified = _q(conn, "SELECT COUNT(DISTINCT c.claim_id) FROM claim c JOIN claim_provenance p USING(claim_id) WHERE p.verified=1")[0][0]
    return {
        "claims": n, "with_source": with_src, "source_rate": round(with_src / n, 3) if n else 0.0,
        "verified": verified, "verified_rate": round(verified / n, 3) if n else 0.0,
        "by_status": dict(_q(conn, "SELECT status,COUNT(*) FROM claim GROUP BY status")),
        "by_route": dict(_q(conn, "SELECT route,COUNT(*) FROM claim GROUP BY route")),
        "multi_source": _q(conn, "SELECT COUNT(*) FROM claim WHERE independent_sources>1")[0][0],
        "with_unmodeled_condition": _q(conn, "SELECT COUNT(*) FROM claim WHERE has_unmodeled_condition=1")[0][0],
        "rejected": dict(_q(conn, "SELECT reason,COUNT(*) FROM rejected_claim GROUP BY reason")),
        "open_conflicts": _q(conn, "SELECT COUNT(*) FROM conflict_queue WHERE status='OPEN'")[0][0],
        "coverage_statements": _q(conn, "SELECT COUNT(*), SUM(approved_by IS NOT NULL) FROM coverage_statement")[0],
        "unresolved_aliases": _q(conn, "SELECT COUNT(*) FROM unresolved_alias")[0][0],
        "entities_without_claims": _q(conn, "SELECT COUNT(*) FROM entity e WHERE NOT EXISTS (SELECT 1 FROM claim c WHERE c.subject_id=e.entity_id OR c.object_id=e.entity_id)")[0][0],
        "by_extractor": dict(_q(conn, "SELECT COALESCE(extractor,'?'),COUNT(*) FROM claim_provenance GROUP BY extractor")),
    }


def quality_report(conn: sqlite3.Connection) -> dict:
    rf, conn.row_factory = conn.row_factory, None  # helpers expect plain tuples
    try:
        return _quality_report(conn)
    finally:
        conn.row_factory = rf


def _quality_report(conn: sqlite3.Connection) -> dict:
    prov = _provenance(conn)
    prov["coverage_statements"] = {"total": prov["coverage_statements"][0] or 0, "approved": prov["coverage_statements"][1] or 0}
    return {"ontoqa": _ontoqa(conn), "pitfalls": _pitfalls(conn), "shacl": _shacl(conn), "provenance": prov}
