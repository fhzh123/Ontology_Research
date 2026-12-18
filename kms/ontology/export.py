"""DB → OWL/RDF (ontology.ttl, abox.ttl) + SHACL (shapes.ttl). Owner: Engineer_1.

Claims are `kms:Claim` nodes (not RDF reification) carrying provenance via prov:wasDerivedFrom → page node → document.
Functional properties are *functional per (subject, scope)*, so they are expressed as `kms:functionalPerScope` + a
SHACL-SPARQL constraint on active claims, never as owl:FunctionalProperty (that would flag scoped values as conflicts).
"""
from __future__ import annotations

import re
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

from rdflib import RDF, RDFS, XSD, BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, PROV, SH, SKOS

KMS = Namespace("https://kms.example/onto#")
DATA = Namespace("https://kms.example/data/")
_XSD_TYPES = {f"xsd:{n}": getattr(XSD, n) for n in ("string", "decimal", "integer", "time", "date", "boolean", "duration")}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$")


def _bind(g: Graph):
    for p, n in (("kms", KMS), ("data", DATA), ("owl", OWL), ("prov", PROV), ("skos", SKOS), ("sh", SH), ("xsd", XSD)):
        g.bind(p, n)


def class_iri(cid: str) -> URIRef:
    return KMS[cid]


def entity_iri(eid: str) -> URIRef:
    return DATA["entity/" + quote(eid, safe="")]


def _typed(value_text, value_num, rng: str | None):
    """Typed literal for a claim value following the property range; fall back to string when lexically invalid."""
    dt = _XSD_TYPES.get(rng or "")
    if dt == XSD.decimal and value_num is not None:
        return Literal(Decimal(repr(float(value_num))).normalize() if value_num == value_num else 0, datatype=XSD.decimal)
    if dt == XSD.integer and value_num is not None and float(value_num).is_integer():
        return Literal(int(value_num), datatype=XSD.integer)
    if dt == XSD.time and value_text and _TIME.match(value_text):
        return Literal(value_text if value_text.count(":") == 2 else value_text + ":00", datatype=XSD.time)
    if value_text is not None:
        return Literal(value_text)
    if value_num is not None:
        try:
            return Literal(Decimal(repr(float(value_num))).normalize(), datatype=XSD.decimal)
        except InvalidOperation:
            return Literal(str(value_num))
    return None


def build_ontology(conn: sqlite3.Connection) -> Graph:
    g = Graph(); _bind(g)
    onto = URIRef("https://kms.example/onto")
    g.add((onto, RDF.type, OWL.Ontology))
    g.add((onto, RDFS.label, Literal("증권 매매·인증 업무 KMS 온톨로지", lang="ko")))
    g.add((KMS.Entity, RDF.type, OWL.Class))
    g.add((KMS.Claim, RDF.type, OWL.Class))
    for cid, ko, parent, defn, rig, origin in conn.execute(
            "SELECT class_id,label_ko,parent_id,definition,rigidity,origin FROM onto_class ORDER BY class_id"):
        c = class_iri(cid)
        g.add((c, RDF.type, OWL.Class))
        g.add((c, RDFS.label, Literal(ko, lang="ko")))
        g.add((c, RDFS.subClassOf, class_iri(parent) if parent else KMS.Entity))
        if defn:
            g.add((c, RDFS.comment, Literal(defn, lang="ko")))
        g.add((c, KMS.rigidity, Literal(rig)))
        g.add((c, KMS.origin, Literal(origin)))
    for pid, ko, kind, dom, rng, tr, fn, defn, origin in conn.execute(
            "SELECT prop_id,label_ko,kind,domain,range,transitive,functional,definition,origin FROM onto_property ORDER BY prop_id"):
        p = KMS[pid]
        g.add((p, RDF.type, OWL.ObjectProperty if kind == "object" else OWL.DatatypeProperty))
        g.add((p, RDFS.label, Literal(ko, lang="ko")))
        if dom:
            g.add((p, RDFS.domain, class_iri(dom)))
        g.add((p, RDFS.range, class_iri(rng) if kind == "object" else _XSD_TYPES.get(rng, XSD.string)))
        if tr:
            g.add((p, RDF.type, OWL.TransitiveProperty))
        if fn:
            g.add((p, KMS.functionalPerScope, Literal(True)))
        if defn:
            g.add((p, RDFS.comment, Literal(defn, lang="ko")))
        g.add((p, KMS.origin, Literal(origin)))
    return g


def build_abox(conn: sqlite3.Connection) -> Graph:
    g = Graph(); _bind(g)
    ranges = {pid: (kind, rng) for pid, kind, rng in conn.execute("SELECT prop_id,kind,range FROM onto_property")}
    for doc_id, title, doc_type, topic in conn.execute("SELECT doc_id,title,doc_type,topic FROM document"):
        d = DATA["doc/" + doc_id]
        g.add((d, RDF.type, PROV.Entity)); g.add((d, RDF.type, KMS.Document))
        g.add((d, RDFS.label, Literal(title, lang="ko"))); g.add((d, KMS.docType, Literal(doc_type)))
    for eid, label, cid, desc in conn.execute("SELECT entity_id,label,class_id,description FROM entity ORDER BY entity_id"):
        e = entity_iri(eid)
        g.add((e, RDF.type, class_iri(cid))); g.add((e, RDF.type, KMS.Entity))
        g.add((e, RDFS.label, Literal(label, lang="ko")))
        if desc:
            g.add((e, RDFS.comment, Literal(desc, lang="ko")))
    for alias, eid in conn.execute("SELECT alias,entity_id FROM entity_alias"):
        g.add((entity_iri(eid), SKOS.altLabel, Literal(alias, lang="ko")))
    for anc, des, depth in conn.execute("SELECT ancestor_id,descendant_id,depth FROM entity_closure WHERE depth=1"):
        g.add((entity_iri(des), KMS.partOf, entity_iri(anc)))
    prov = {}
    for r in conn.execute("SELECT claim_id,chunk_id,doc_id,role,quote,span_start,span_end,verified,extractor FROM claim_provenance"):
        prov.setdefault(r[0], []).append(r)
    pages = {cid: (page, doc) for cid, page, doc in conn.execute("SELECT chunk_id,page,doc_id FROM chunk")}
    cols = ("claim_id,subject_id,prop_id,object_id,value_text,value_num,unit,scope,condition_text,"
            "has_unmodeled_condition,valid_from,valid_to,status,route,confidence,independent_sources")
    for (cl, subj, prop, obj, vt, vn, unit, scope, cond, unm, vf, vto, status, route, conf, nsrc) in conn.execute(
            f"SELECT {cols} FROM claim ORDER BY claim_id"):
        c = DATA["claim/" + cl]
        g.add((c, RDF.type, KMS.Claim)); g.add((c, RDF.type, PROV.Entity))
        g.add((c, KMS.subject, entity_iri(subj))); g.add((c, KMS.property, KMS[prop]))
        g.add((c, KMS.scope, Literal(scope or "")))
        g.add((c, KMS.status, Literal(status))); g.add((c, KMS.route, Literal(route)))
        g.add((c, KMS.confidence, Literal(float(conf), datatype=XSD.double)))
        g.add((c, KMS.independentSources, Literal(int(nsrc), datatype=XSD.integer)))
        if obj:
            g.add((c, KMS.object, entity_iri(obj)))
            g.add((c, KMS.valueKey, Literal(str(entity_iri(obj)))))
            if status == "ACTIVE" and not scope:
                g.add((entity_iri(subj), KMS[prop], entity_iri(obj)))  # convenience shortcut for graph views
        else:
            lit = _typed(vt, vn, ranges.get(prop, ("datatype", "xsd:string"))[1])
            if lit is not None:
                g.add((c, KMS.value, lit))
            g.add((c, KMS.valueKey, Literal(f"{vt}|{vn}|{unit}")))
        if unit:
            g.add((c, KMS.unit, Literal(unit)))
        if cond:
            g.add((c, KMS.conditionText, Literal(cond, lang="ko")))
        g.add((c, KMS.hasUnmodeledCondition, Literal(bool(unm))))
        if vf:
            g.add((c, KMS.validFrom, Literal(vf)))
        if vto:
            g.add((c, KMS.validTo, Literal(vto)))
        for (_c, chunk_id, doc_id, role, q, s0, s1, ver, extractor) in prov.get(cl, []):
            page, _doc = pages.get(chunk_id, (None, doc_id))
            page_node = DATA[f"doc/{doc_id}/p{page:03d}"] if page else DATA["doc/" + doc_id]
            if page:
                g.add((page_node, RDF.type, KMS.Page)); g.add((page_node, PROV.wasDerivedFrom, DATA["doc/" + doc_id]))
                g.add((page_node, KMS.pageNumber, Literal(page, datatype=XSD.integer)))
            g.add((c, PROV.wasDerivedFrom, page_node))
            span = BNode()
            g.add((c, KMS.evidence, span))
            g.add((span, RDF.type, KMS.SourceSpan))
            g.add((span, KMS.chunk, Literal(chunk_id))); g.add((span, KMS.quote, Literal(q)))
            g.add((span, KMS.spanStart, Literal(s0, datatype=XSD.integer))); g.add((span, KMS.spanEnd, Literal(s1, datatype=XSD.integer)))
            g.add((span, KMS.verified, Literal(bool(ver)))); g.add((span, KMS.role, Literal(role)))
            if extractor:
                g.add((c, PROV.wasAttributedTo, DATA["agent/" + quote(extractor, safe="")]))
    # functional slots: one node per (subject, functional property, scope); distinct ACTIVE values -> SHACL maxCount 1
    for sid, pid, scope, keys in conn.execute(
            "SELECT c.subject_id,c.prop_id,c.scope,GROUP_CONCAT(DISTINCT COALESCE(c.object_id, c.value_text||'|'||COALESCE(c.value_num,''))) "
            "FROM claim c JOIN onto_property p USING(prop_id) WHERE p.functional=1 AND c.status='ACTIVE' GROUP BY 1,2,3"):
        slot = DATA["slot/" + quote(f"{sid}|{pid}|{scope}", safe="")]
        g.add((slot, RDF.type, KMS.FunctionalSlot)); g.add((slot, KMS.slotSubject, entity_iri(sid)))
        g.add((slot, KMS.slotProperty, KMS[pid])); g.add((slot, KMS.scope, Literal(scope or "")))
        for k in sorted(set((keys or "").split(","))):
            g.add((slot, KMS.slotValue, Literal(k)))
    return g


_PREFIXES = """PREFIX kms: <https://kms.example/onto#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>"""

_SPARQL = {
    "datatype": ("클레임 값의 데이터타입이 속성 range(xsd:*)와 다름",
                 """SELECT $this ?p ?v WHERE {
  $this kms:property ?p ; kms:value ?v . ?p rdfs:range ?r .
  FILTER(STRSTARTS(STR(?r), STR(xsd:)) && datatype(?v) != ?r) }"""),
    "range": ("object 클레임의 목적어가 속성 range 클래스(또는 하위클래스) 인스턴스가 아님",
              """SELECT $this ?p ?o WHERE {
  $this kms:property ?p ; kms:object ?o . ?p rdfs:range ?r .
  FILTER NOT EXISTS { ?o a/rdfs:subClassOf* ?r } }"""),
}
_SPARQL_WARN = {
    "domain": ("클레임 주체가 속성 domain 클래스(또는 하위클래스) 인스턴스가 아님",
               """SELECT $this ?p ?s WHERE {
  $this kms:subject ?s ; kms:property ?p . ?p rdfs:domain ?d .
  FILTER NOT EXISTS { ?s a/rdfs:subClassOf* ?d } }"""),
}


def build_shapes() -> Graph:
    g = Graph(); _bind(g)
    g.add((KMS.ShapesPrefixes, RDF.type, OWL.Ontology))
    for pfx, ns in (("kms", str(KMS)), ("rdfs", str(RDFS)), ("xsd", str(XSD))):
        d = BNode()
        g.add((KMS.ShapesPrefixes, SH.declare, d))
        g.add((d, SH.prefix, Literal(pfx))); g.add((d, SH.namespace, Literal(ns, datatype=XSD.anyURI)))

    def sparql_shape(name, msg, query, severity=SH.Violation):
        s = KMS[f"{name.capitalize()}Shape"]
        g.add((s, RDF.type, SH.NodeShape)); g.add((s, SH.targetClass, KMS.Claim))
        c = BNode(); g.add((s, SH.sparql, c))
        g.add((c, RDF.type, SH.SPARQLConstraint)); g.add((c, SH.message, Literal(msg, lang="ko")))
        g.add((c, SH.prefixes, KMS.ShapesPrefixes)); g.add((c, SH.select, Literal(_PREFIXES + "\n" + query)))
        g.add((c, SH.severity, severity))

    claim = KMS.ClaimShape
    g.add((claim, RDF.type, SH.NodeShape)); g.add((claim, SH.targetClass, KMS.Claim))
    for path, kw in ((KMS.subject, {"minCount": 1, "maxCount": 1}), (KMS.property, {"minCount": 1, "maxCount": 1}),
                     (PROV.wasDerivedFrom, {"minCount": 1}), (KMS.value, {"maxCount": 1}), (KMS.object, {"maxCount": 1})):
        p = BNode(); g.add((claim, SH.property, p)); g.add((p, SH.path, path))
        if "minCount" in kw:
            g.add((p, SH.minCount, Literal(kw["minCount"])))
        if "maxCount" in kw:
            g.add((p, SH.maxCount, Literal(kw["maxCount"])))
        if path == KMS.subject:
            g.add((p, SH["class"], KMS.Entity))
    p = BNode(); g.add((claim, SH.property, p)); g.add((p, SH.path, KMS.confidence))
    g.add((p, SH.datatype, XSD.double)); g.add((p, SH.minInclusive, Literal(0.0))); g.add((p, SH.maxInclusive, Literal(1.0)))
    slot = KMS.FunctionalSlotShape
    g.add((slot, RDF.type, SH.NodeShape)); g.add((slot, SH.targetClass, KMS.FunctionalSlot))
    p = BNode(); g.add((slot, SH.property, p)); g.add((p, SH.path, KMS.slotValue)); g.add((p, SH.maxCount, Literal(1)))
    g.add((p, SH.message, Literal("functional 속성: 같은 (주체, scope)에 서로 다른 ACTIVE 값이 둘 이상", lang="ko")))
    ent = KMS.EntityShape
    g.add((ent, RDF.type, SH.NodeShape)); g.add((ent, SH.targetClass, KMS.Entity))
    p = BNode(); g.add((ent, SH.property, p)); g.add((p, SH.path, RDFS.label)); g.add((p, SH.minCount, Literal(1)))
    for name, (msg, q) in _SPARQL.items():
        sparql_shape(name, msg, q)
    for name, (msg, q) in _SPARQL_WARN.items():
        sparql_shape(name, msg, q, SH.Warning)
    return g


def export_ttl(conn: sqlite3.Connection, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, g in (("ontology.ttl", build_ontology(conn)), ("abox.ttl", build_abox(conn)), ("shapes.ttl", build_shapes())):
        p = out_dir / name
        g.serialize(destination=str(p), format="turtle")
        paths.append(p)
    return paths
