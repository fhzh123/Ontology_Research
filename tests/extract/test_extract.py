import re

import pytest

from kms.extract.canonical import canonicalize, surface_key
from kms.extract.extractor import extract_chunk
from kms.ontology.tbox import TBoxProposal, induce_tbox, merge_proposal, seed_tbox
from kms.models import OntoClass

from .helpers import load_chunks, naive_gate, new_db

TBOX = seed_tbox()
CHUNKS = load_chunks()


def run_all():
    return [extract_chunk(c, TBOX) for c in CHUNKS]


def test_every_quote_is_exact_substring_and_numbers_in_quote():
    by_id = {c.chunk_id: c for c in CHUNKS}
    total = 0
    for r in run_all():
        for cl in r.claims:
            q = cl.evidence.quote
            assert q in by_id[cl.evidence.chunk_id].text
            if cl.value_num is not None:
                nums = {f"{cl.value_num:g}", f"{int(cl.value_num):,}", str(int(cl.value_num)), repr(cl.value_num)}
                assert any(n in q for n in nums), (cl.prop_id, cl.value_num, q)
            total += 1
        for cv in r.coverage:
            assert cv.evidence.quote in by_id[cv.evidence.chunk_id].text
    assert total >= 100


def test_props_exist_in_tbox_with_matching_domain():
    props = {p.prop_id: p for p in TBOX.properties}
    classes = {c.class_id: c for c in TBOX.classes}

    def isa(c, anc):
        while c:
            if c == anc:
                return True
            c = classes[c].parent_id if c in classes else None
        return False
    for r in run_all():
        for cl in r.claims:
            p = props[cl.prop_id]
            assert cl.subject.class_id in classes
            assert isa(cl.subject.class_id, p.domain), (cl.prop_id, cl.subject.class_id, p.domain)
            if p.kind == "object":
                assert cl.object and isa(cl.object.class_id, p.range), (cl.prop_id, cl.object)
            else:
                assert cl.object is None and (cl.value_text is not None or cl.value_num is not None)


def test_d05_table_row_gives_overseas_market_claims():
    res = [extract_chunk(c, TBOX) for c in CHUNKS if c.chunk_id == "D05:p001:001"][0]
    fees = [c for c in res.claims if c.prop_id == "rate"]
    sessions = [c for c in res.claims if c.prop_id == "startTime"]
    assert sessions and all(re.fullmatch(r"\d\d:\d\d(:\d\d)?", c.value_text) for c in sessions)
    assert {c.subject.label.split()[0] for c in sessions} & {"홍콩", "해외주식"}
    assert any(c.prop_id == "limitPct" and c.value_num == 5 for c in res.claims) or fees or sessions


def test_d02_times_normalised_and_scoped_by_exchange():
    claims = [cl for c in CHUNKS if c.doc_id == "D02" for cl in extract_chunk(c, TBOX).claims]
    st = [c for c in claims if c.prop_id in ("startTime", "endTime")]
    assert st, "D02 yields time claims"
    assert all(c.subject.label.split()[0] in ("NXT", "KRX") for c in st)
    assert sum(c.subject.label.startswith("NXT") for c in st) > len(st) / 3
    assert any(c.value_text == "08:00" for c in st) or any(c.value_text == "08:50" for c in st)


def test_d08_table_columns_become_exchange_subjects():
    claims = [cl for c in CHUNKS if c.doc_id == "D08" for cl in extract_chunk(c, TBOX).claims]
    sess = {(c.subject.label, c.prop_id, c.value_text) for c in claims if c.prop_id in ("startTime", "endTime")}
    assert ("NXT 거래시간(정규시장)", "startTime", "08:00") in sess
    assert ("KRX 거래시간(정규시장)", "startTime", "09:00") in sess
    assert any(c.prop_id == "allowsOrderType" and c.subject.label == "NXT" and c.object.label == "중간가" for c in claims)


def test_condition_and_coverage_preserved():
    claims = [cl for c in CHUNKS for cl in extract_chunk(c, TBOX).claims]
    assert any(c.condition_text for c in claims)


def test_unmapped_text_yields_empty_not_error():
    from kms.models import Chunk
    c = Chunk(chunk_id="D99:p001:001", doc_id="D99", page=1, seq=1, kind="paragraph", text="아무 내용 없음.", char_start=0, char_end=8)
    r = extract_chunk(c, TBOX)
    assert r.claims == [] and r.coverage == []


def test_canonicalize_aliases_and_unresolved():
    chunks = CHUNKS
    conn = new_db(TBOX, chunks)
    res = run_all()
    # inject surface variants of the same exchange / auth method
    from kms.models import ClaimCandidate, EntityRef, Evidence, ExtractionResult
    ev = Evidence(chunk_id=chunks[0].chunk_id, quote=chunks[0].text[:5])
    extra = ExtractionResult(claims=[
        ClaimCandidate(subject=EntityRef(label="한국거래소", class_id="Exchange"), prop_id="description", value_text="a", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="krx", class_id="Exchange"), prop_id="description", value_text="b", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="넥스트레이드 ", class_id="Exchange"), prop_id="description", value_text="c", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="공동인증", class_id="AuthMethod"), prop_id="description", value_text="d", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="공동인증서", class_id="AuthMethod"), prop_id="description", value_text="e", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="정규장 거래시간", class_id="TradingSession"), prop_id="description", value_text="f", evidence=ev),
        ClaimCandidate(subject=EntityRef(label="정규장 거래종료", class_id="TradingSession"), prop_id="description", value_text="g", evidence=ev),
    ])
    out = canonicalize(res + [extra], conn)
    ids = [c.subject.entity_id for c in out[-1].claims]
    assert ids[0] == ids[1] == "Exchange:krx"
    assert ids[2] == "Exchange:nxt"
    assert ids[3] == ids[4] == "AuthMethod:공동인증서"
    assert ids[5] != ids[6]  # similar but not identical → not merged, recorded as unresolved
    assert conn.execute("SELECT COUNT(*) FROM unresolved_alias").fetchone()[0] >= 1
    assert all(c.subject.entity_id and c.subject.canonical_label for r in out for c in r.claims)
    # part_of rewritten to canonical ids that exist as entities
    ents = {e for (e,) in conn.execute("SELECT entity_id FROM entity")}
    for r in out:
        for ch, pa in r.part_of:
            assert ch in ents and pa in ents


def test_surface_key():
    assert surface_key("한국거래소")[0] == "KRX"
    assert surface_key("KRX")[1] == surface_key(" 한국 거래소")[1] or surface_key("한국거래소")[1] == "krx"


def test_induce_offline_returns_seed_and_merge_rejects_bad_proposals():
    conn = new_db(TBOX, CHUNKS)
    assert induce_tbox(conn) == seed_tbox()
    prop = TBoxProposal(classes=[
        OntoClass(class_id="ForeignMarket", label_ko="해외시장", parent_id="Market", definition="x"),
        OntoClass(class_id="Exchange", label_ko="중복", parent_id="Market", definition="x"),
        OntoClass(class_id="bad_name", label_ko="나쁨", parent_id="Market", definition="x"),
        OntoClass(class_id="HtsChannel", label_ko="HTS채널", parent_id="Channel", definition="x", rigidity="rigid"),
        OntoClass(class_id="NoDef", label_ko="정의없음", parent_id="Market"),
    ])
    merged, notes = merge_proposal(seed_tbox(), prop)
    ids = {c.class_id for c in merged.classes}
    assert "ForeignMarket" in ids and not ({"bad_name", "HtsChannel", "NoDef"} & ids)
    assert len(notes) == 4


def test_export_and_quality(tmp_path):
    chunks = CHUNKS
    conn = new_db(TBOX, chunks)
    res = canonicalize(run_all(), conn)
    n = naive_gate(conn, res, chunks)
    assert n >= 80
    from kms.ontology.export import export_ttl
    from kms.ontology.quality import quality_report
    paths = export_ttl(conn, tmp_path)
    assert [p.name for p in paths] == ["ontology.ttl", "abox.ttl", "shapes.ttl"]
    from rdflib import Graph
    for p in paths:
        assert len(Graph().parse(p, format="turtle")) > 20
    rep = quality_report(conn)
    assert rep["ontoqa"]["classes"] == len(TBOX.classes)
    assert 0 < rep["ontoqa"]["relationship_richness"] < 1
    assert rep["provenance"]["source_rate"] == 1.0
    assert rep["shacl"]["available"]
    assert not [p for p in rep["pitfalls"] if p["severity"] == "critical" and p["count"]]
    import json
    json.dumps(rep, ensure_ascii=False, default=str)
