"""Tests for OntoBench-Gen (kms/eval_v2/generate.py) — domain-neutral & firewalled."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import kms.eval_v2.generate as gen_mod
from kms.eval_v2.corpus import build_raw_corpus
from kms.eval_v2.nugget_spec import SPEC_KO
from kms.eval_v2.generate import (
    ARCHETYPES,
    BM25Index,
    CandidateSlot,
    ChunkRec,
    _GEN_SYS,
    _LLMGeneratedItem,
    _LLMScope,
    _LLMSpan,
    _LLMNugget,
    _a2_leaked_entities,
    _ground_and_assemble,
    _has_disjoint_doc_scopes,
    build_bridge_graph,
    compute_target,
    detect_anchors,
    generate,
    is_illustrative_list,
    load_corpus_chunks,
    locate_span,
    plan_archetype_quotas,
    plan_doc_quotas,
    validate_nugget_format,
)


def _build_hr_corpus_db(tmp_path: Path) -> Path:
    """Create a domain-neutral HR / leave-policy raw_corpus.db (zero finance words)."""
    src = tmp_path / "src_hr.db"
    conn = sqlite3.connect(src)
    conn.executescript(
        """
        CREATE TABLE document(
            doc_id TEXT PRIMARY KEY, title TEXT, filename TEXT, path TEXT,
            doc_type TEXT, topic TEXT, sha256 TEXT, page_count INT
        );
        CREATE TABLE chunk(
            chunk_id TEXT PRIMARY KEY, doc_id TEXT, page INT, seq INT,
            kind TEXT, section_path TEXT, text TEXT, char_start INT, char_end INT, source TEXT
        );
        """
    )
    docs = [
        ("H01", "취업규칙_연차휴가규정", "사규", [
            ("heading", ["제1장 연차유급휴가"], "제1장 연차유급휴가"),
            ("paragraph", ["제1장 연차유급휴가", "부여기준"],
             "근속 1년 이상 직원은 연간 연차유급휴가 15일을 부여한다. 단, 전년도 출근율 80% 미만 시 매월 개근 1일만 부여한다."),
            ("paragraph", ["제1장 연차유급휴가", "특별휴가 분류"],
             "특별휴가에 속하는 유형: 출산휴가, 배우자출산휴가, 난임치료휴가. 특별휴가는 유급으로 처리하며 근속기간에 산입한다."),
            ("paragraph", ["제1장 연차유급휴가", "신청 절차"],
             "1. 사내 HR 포털에 로그인한다.\n2. 휴가신청서를 작성하여 최소 3영업일 전 제출한다.\n3. 부서장 승인 후 인사팀에 자동 접수된다."),
            ("paragraph", ["제1장 연차유급휴가", "유연근무"],
             "유연근무제 코어타임은 10:00 ~ 16:00이며, 사내 HR 포털에서만 신청 가능하다."),
        ]),
        ("H02", "복리후생_경조휴가지침", "지침", [
            ("heading", ["경조휴가 기준"], "경조휴가 기준"),
            ("paragraph", ["경조휴가 기준", "허용 대상"],
             "유급 경조휴가 대상은 총 4개(본인결혼, 자녀출산, 부모상, 조부모상)에 한함. 본인결혼은 5일 및 경조금 100만원을 지급한다."),
            ("paragraph", ["경조휴가 기준", "연차 개정"],
             "2026.01.01 개정 시행: 근속 1년 이상 직원의 기본 연차유급휴가를 17일로 확대 변경한다(기존 15일 규정 대체)."),
            ("paragraph", ["경조휴가 기준", "신청 절차"],
             "① HR 포털에서 경조휴가 신청서를 작성한다.\n② 청첩장 등 증빙서류를 첨부한다.\n③ 부서장 승인 후 인사팀 확인을 거쳐 지급한다."),
            ("paragraph", ["경조휴가 기준", "PDF띄어쓰기테스트"],
             "출산휴가는90일유급휴가를부여하며다태아의경우120일로확대적용한다."),
        ]),
    ]
    for doc_id, title, dtype, chs in docs:
        conn.execute(
            "INSERT INTO document VALUES (?, ?, ?, ?, ?, ?, ?, 2)",
            (doc_id, title, f"{doc_id}.pdf", f"/tmp/{doc_id}.pdf", dtype, title, "a" * 64),
        )
        pos = 0
        for idx, (kind, sp, text) in enumerate(chs, 1):
            page = 1 if idx <= 3 else 2
            conn.execute(
                "INSERT INTO chunk VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'text')",
                (f"{doc_id}:p{page:03d}:{idx:03d}", doc_id, page, idx, kind, json.dumps(sp, ensure_ascii=False),
                 text, pos, pos + len(text)),
            )
            pos += len(text) + 1
    conn.commit()
    conn.close()

    raw = tmp_path / "raw_corpus.db"
    build_raw_corpus(src, raw)
    return raw


class _FakeGeneratorLLM:
    """Deterministic fake generator LLM producing valid archetype-specific outputs (and 1 bad quote)."""

    def __init__(self, *, inject_bad_first: bool = False):
        self.offline = False
        self.concurrency = 1
        self.calls = 0
        self.cache_hits = 0
        self.s = type("S", (), {"provider": "openai", "model": "gpt-5.1"})()
        self.inject_bad_first = inject_bad_first

    def complete_json(self, system: str, user: str, model, **kwargs):
        self.calls += 1
        # Parse target archetype and chunks from user prompt
        arch = "A1"
        for line in user.splitlines():
            if line.startswith("목표 아키타입:"):
                arch = line.split(":", 1)[1].strip()
                break

        # Extract chunk_id -> text blocks from prompt
        chunks: list[tuple[str, str]] = []
        for block in user.split("\n\n---\n\n"):
            if "[chunk_id:" not in block:
                continue
            header = block[block.index("[chunk_id:") :]
            first_nl = header.index("\n")
            cid = header.split("chunk_id:", 1)[1].split("|", 1)[0].strip()
            body = header[first_nl + 1 :].strip()
            chunks.append((cid, body))

        if self.inject_bad_first and self.calls == 1 and arch != "A8":
            return _LLMGeneratedItem(
                question=f"존재하지 않는 인용 테스트 질문 #{self.calls}?",
                scope=_LLMScope(subject="테스트", predicate="테스트"),
                expected_state="ANSWERABLE",
                reference_answer="테스트",
                nuggets=[_LLMNugget(nid="n1", kind="value", value="999", span_ids=["s1"])],
                spans=[_LLMSpan(sid="s1", chunk_id=chunks[0][0], text="이 문장은 원문에 전혀 존재하지 않습니다")],
                proof_groups=[["s1"]],
            )

        if arch == "A8":
            return _LLMGeneratedItem(
                question=f"사내 안식년 유급휴가 급여 지급 비율은 어떻게 되나요? (항목 {self.calls})",
                scope=_LLMScope(subject="안식년 유급휴가", predicate="급여 지급 비율"),
                expected_state="UNKNOWN_ABSTAIN",
                reference_answer="문서에 안식년 유급휴가 관련 내용이 없어 확인할 수 없습니다.",
                nuggets=[],
                spans=[],
                proof_groups=[],
            )

        c0_id, c0_txt = chunks[0]
        q0 = c0_txt[: min(45, len(c0_txt))].strip()

        if arch == "A6":
            return _LLMGeneratedItem(
                question=f"사촌 결혼 시 유급 경조휴가를 사용할 수 있나요? (항목 {self.calls})",
                scope=_LLMScope(subject="사촌 결혼", predicate="경조휴가 가능 여부"),
                expected_state="LCWA_NEGATIVE",
                reference_answer="유급 경조휴가 대상 목록에 포함되지 않아 불가합니다.",
                nuggets=[_LLMNugget(nid="n1", kind="state", value="DISALLOWED", polarity="neg", vital=True, span_ids=["s1"])],
                spans=[_LLMSpan(sid="s1", chunk_id=c0_id, text=q0)],
                proof_groups=[["s1"]],
                a6_is_exhaustive_list=True,
            )

        if arch == "A7":
            if len(chunks) >= 2:
                c1_id, c1_txt = chunks[1]
                q1 = c1_txt[: min(45, len(c1_txt))].strip()
            else:
                c1_id, q1 = c0_id, c0_txt[-min(35, len(c0_txt)) :].strip()
            return _LLMGeneratedItem(
                question=f"근속 1년 이상 직원의 기본 연차 부여 일수가 문서마다 다른가요? (항목 {self.calls})",
                scope=_LLMScope(subject="근속 1년 이상 직원", predicate="연차 부여 일수"),
                expected_state="CONFLICTING_SOURCES",
                reference_answer="취업규칙은 15일, 2026년 개정 지침은 17일로 상이합니다.",
                nuggets=[
                    _LLMNugget(nid="n1", kind="value", value="15", unit="일", comparator="eq", vital=True, span_ids=["s1"]),
                    _LLMNugget(nid="n2", kind="value", value="17", unit="일", comparator="eq", vital=True, span_ids=["s2"]),
                ],
                spans=[
                    _LLMSpan(sid="s1", chunk_id=c0_id, text=q0),
                    _LLMSpan(sid="s2", chunk_id=c1_id, text=q1),
                ],
                proof_groups=[["s1", "s2"]],
                a7_same_scope=True,
                a7_same_scope_reason="두 구간 모두 근속 1년 이상 직원의 기본 연차유급휴가 부여 일수 규정을 다룸(기존 15일 vs 2026년 개정 17일)",
            )

        # A1..A5
        state = "PARTIAL_CONSTRAINT_VIOLATION" if arch == "A3" else "ANSWERABLE"
        spans = [_LLMSpan(sid="s1", chunk_id=c0_id, text=q0)]
        pg = ["s1"]
        if len(chunks) >= 2 and arch in ("A2", "A3", "A4", "A5"):
            c1_id, c1_txt = chunks[1]
            spans.append(_LLMSpan(sid="s2", chunk_id=c1_id, text=c1_txt[: min(40, len(c1_txt))].strip()))
            pg.append("s2")
        return _LLMGeneratedItem(
            question=f"[{arch}] 인사·휴가 규정 기준은 무엇인가요? (항목 {self.calls})",
            scope=_LLMScope(subject="직원", predicate=f"{arch} 기준", conditions=["근속 1년 이상"]),
            expected_state=state,
            reference_answer="규정에 명시된 기준을 따릅니다.",
            nuggets=[_LLMNugget(nid="n1", kind="value", value="15", unit="일", comparator="eq", vital=True, span_ids=pg)],
            spans=spans,
            proof_groups=[pg],
        )


# ───────── 1. Domain neutrality & anchor detection ─────────
def test_generate_source_has_no_hardcoded_financial_terms():
    src = Path(gen_mod.__file__).read_text(encoding="utf-8")
    for forbidden in ("KRX", "NXT", "코스피", "코스닥", "호가단위", "증거금", "매매시간", "증권거래세"):
        assert forbidden not in src, f"Financial term leaked into generate.py: {forbidden}"


def test_anchors_and_bridge_graph_on_hr_corpus(tmp_path):
    raw = _build_hr_corpus_db(tmp_path)
    chunks, docs = load_corpus_chunks(raw)
    assert set(docs.keys()) == {"H01", "H02"}

    anchors = detect_anchors(chunks)
    all_types = {h.anchor_type for hs in anchors.values() for h in hs}
    assert all_types == {"quantity_time", "closure_list", "procedure", "hierarchy", "exception_revision"}

    graph = build_bridge_graph(chunks, anchors)
    edge_types = {e.edge_type for es in graph.values() for e in es}
    assert "bridge_entity" in edge_types
    assert "tension" in edge_types  # H01 (15일) vs H02 (17일, 개정 시행)
    assert "procedure_chain" in edge_types


# ───────── 2. Target formula & quotas ─────────
def test_target_formula_and_doc_quotas():
    # Mirror the 10-doc corpus (554 body chunks, 9 docs >= 20 body chunks, 1 small doc)
    body_counts = {"D01": 87, "D02": 53, "D03": 141, "D04": 77, "D05": 49, "D06": 21, "D07": 72, "D08": 21, "D09": 29, "D10": 4}
    fake_chunks = [
        ChunkRec(f"{d}:p001:{i:03d}", d, d, 1, i, "paragraph", (), "본문 텍스트입니다." * 4)
        for d, n in body_counts.items()
        for i in range(n)
    ]
    t = compute_target(fake_chunks)
    assert t == 100

    quotas = plan_doc_quotas(body_counts, 5 * t, final_target=t)
    assert sum(quotas.values()) == 500
    for d, cnt in body_counts.items():
        if cnt >= 20:
            assert quotas[d] >= 15, f"{d} below floor: {quotas[d]}"
        assert quotas[d] <= 100, f"{d} exceeds 20% cap: {quotas[d]}"
    assert quotas["D10"] >= 1

    aq = plan_archetype_quotas(500)
    assert sum(aq.values()) == 500
    assert set(aq.keys()) == set(ARCHETYPES)
    assert all(v >= 40 for v in aq.values())


# ───────── 3. Span offset grounding & BM25 ─────────
def test_locate_span_exact_whitespace_and_unspaced_pdf():
    text = "출산휴가는90일유급휴가를부여하며  다태아의 경우 120일로 확대 적용한다."
    # Exact
    r1 = locate_span(text, "다태아의 경우 120일")
    assert r1 is not None and text[r1[0] : r1[1]] == r1[2] == "다태아의 경우 120일"
    # Whitespace-collapsed
    r2 = locate_span(text, "부여하며 다태아의 경우")
    assert r2 is not None and text[r2[0] : r2[1]] == r2[2]
    # Unspaced PDF matched from spaced LLM quote
    r3 = locate_span(text, "출산휴가는 90일 유급휴가를 부여하며")
    assert r3 is not None and text[r3[0] : r3[1]] == r3[2] == "출산휴가는90일유급휴가를부여하며"
    # Non-existent
    assert locate_span(text, "존재하지 않는 문구") is None


def test_bm25_ranks_near_miss_chunks_on_unspaced_korean(tmp_path):
    raw = _build_hr_corpus_db(tmp_path)
    chunks, _ = load_corpus_chunks(raw)
    bm25 = BM25Index(chunks)
    hits = bm25.search("출산휴가 90일 다태아 유급휴가", top_k=5)
    assert hits and hits[0][0] == "H02:p002:005"
    assert all(hits[i][1] >= hits[i + 1][1] for i in range(len(hits) - 1))


# ───────── 4. End-to-end generate() on HR corpus with fake LLM ─────────
def test_generate_end_to_end_contract_and_backfill(monkeypatch, tmp_path):
    raw = _build_hr_corpus_db(tmp_path)
    fake_llm = _FakeGeneratorLLM(inject_bad_first=True)
    monkeypatch.setattr(gen_mod, "get_role_llm", lambda role: fake_llm)

    out_jsonl = tmp_path / "candidates.jsonl"
    stats = generate(raw, out_jsonl, target=4, seed=42, max_candidates=16)

    assert stats["generated"] == 16
    assert stats["dropped"].get("no_grounded_spans", 0) >= 1  # bad quote dropped & backfilled
    assert out_jsonl.exists()

    chunks, _ = load_corpus_chunks(raw)
    chunk_text_by_id = {c.chunk_id: c.text for c in chunks}

    records = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(records) == 16
    assert {r["archetype"] for r in records} == set(ARCHETYPES)

    for rec in records:
        # Required top-level fields
        assert set(rec.keys()) == {
            "qid", "archetype", "question", "scope", "expected_state",
            "reference_answer", "nuggets", "spans", "proof_groups",
            "neg_certificate", "gen", "tier", "sni", "qc",
        }
        assert rec["tier"] is None and rec["sni"] is None
        assert rec["qc"] == {"g1": None, "g2": None, "g3": None, "g4": None, "g5": "pending"}
        assert rec["gen"]["model"] == "openai:gpt-5.1"

        # Exact span offset & sha1 invariant
        sids = set()
        for sp in rec["spans"]:
            sids.add(sp["sid"])
            ct = chunk_text_by_id[sp["chunk_id"]]
            assert 0 <= sp["start"] < sp["end"] <= len(ct)
            assert ct[sp["start"] : sp["end"]] == sp["text"]
            assert sp["sha1"] == hashlib.sha1(sp["text"].encode("utf-8")).hexdigest()

        arch = rec["archetype"]
        if arch == "A8":
            assert rec["expected_state"] == "UNKNOWN_ABSTAIN"
            assert rec["nuggets"] == [] and rec["spans"] == [] and rec["proof_groups"] == []
            assert len(rec["neg_certificate"]) > 0
            assert all(c["label"] is None for c in rec["neg_certificate"])
        elif arch == "A6":
            assert rec["expected_state"] == "LCWA_NEGATIVE"
            assert len(rec["spans"]) >= 1
            assert len(rec["neg_certificate"]) > 0
            assert all(c["label"] is None for c in rec["neg_certificate"])
        elif arch == "A7":
            assert rec["expected_state"] == "CONFLICTING_SOURCES"
            assert len(rec["spans"]) >= 2
            assert len({s["text"] for s in rec["spans"]}) >= 2
            assert any(c.startswith("동일범위근거:") for c in rec["scope"]["conditions"])
            assert rec["neg_certificate"] == []
        else:
            assert len(rec["spans"]) >= 1
            assert len(rec["nuggets"]) >= 1
            assert rec["neg_certificate"] == []

        for n in rec["nuggets"]:
            assert all(sid in sids for sid in n["span_ids"])
        for pg in rec["proof_groups"]:
            assert all(sid in sids for sid in pg)


# ───────── 5. A7 same-scope gate & A6 illustrative-list rejection ─────────
def test_a7_same_scope_gate_reclassifies_or_drops_false_conflicts():
    c_reg = ChunkRec("R01:p001:001", "R01", "인사규정(정규직)", 1, 1, "paragraph", ("연차",), "근속 1년 이상 직원은 연차 15일을 부여한다.")
    c_con = ChunkRec("R02:p001:001", "R02", "인사규정(계약직)", 1, 1, "paragraph", ("연차",), "근속 1년 이상 직원은 연차 11일을 부여한다.")
    c_rev = ChunkRec("R03:p001:001", "R03", "인사규정_통합(정규직,계약직)", 1, 1, "paragraph", ("연차",), "정규직 근속 1년 이상 직원은 연차 17일을 부여한다.")
    chunks_by_id = {c.chunk_id: c for c in (c_reg, c_con, c_rev)}
    bm25 = BM25Index(list(chunks_by_id.values()))

    # Disjoint doc-title scopes detected
    assert _has_disjoint_doc_scopes(c_reg, c_con) is True
    assert _has_disjoint_doc_scopes(c_reg, c_rev) is False

    # Case A: LLM falsely asserts same_scope=True across disjoint scopes (정규직 vs 계약직) -> DROPPED
    slot_disjoint = CandidateSlot("A7", "R01", c_reg.chunk_id, "quantity_time", [c_reg.chunk_id, c_con.chunk_id])
    bad_conflict = _LLMGeneratedItem(
        question="근속 1년 이상 직원의 연차가 15일인지 11일인지 규정이 서로 다른가요?",
        scope=_LLMScope(subject="직원", predicate="연차"),
        expected_state="CONFLICTING_SOURCES",
        reference_answer="15일과 11일로 충돌합니다.",
        nuggets=[
            _LLMNugget(nid="n1", kind="value", value="15", unit="일", span_ids=["s1"]),
            _LLMNugget(nid="n2", kind="value", value="11", unit="일", span_ids=["s2"]),
        ],
        spans=[
            _LLMSpan(sid="s1", chunk_id=c_reg.chunk_id, text="연차 15일을 부여한다"),
            _LLMSpan(sid="s2", chunk_id=c_con.chunk_id, text="연차 11일을 부여한다"),
        ],
        proof_groups=[["s1", "s2"]],
        a7_same_scope=True,
        a7_same_scope_reason="둘 다 근속 1년 이상 직원 연차",
    )
    rec, reason = _ground_and_assemble("Q0001", slot_disjoint, bad_conflict, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec is None and reason == "a7_disjoint_doc_scope"

    # Case B: LLM recognizes different scopes (a7_same_scope=False, ANSWERABLE, conditional question) -> reclassified to A3
    reclass_item = _LLMGeneratedItem(
        question="근속 1년 이상인 경우 정규직과 계약직에게 각각 며칠의 연차가 부여되나요?",
        scope=_LLMScope(subject="근속 1년 이상 직원", predicate="연차 일수", conditions=["정규직/계약직 구분"]),
        expected_state="ANSWERABLE",
        reference_answer="정규직은 15일, 계약직은 11일입니다.",
        nuggets=[
            _LLMNugget(nid="n1", kind="value", value="15", unit="일", span_ids=["s1"]),
            _LLMNugget(nid="n2", kind="value", value="11", unit="일", span_ids=["s2"]),
        ],
        spans=[
            _LLMSpan(sid="s1", chunk_id=c_reg.chunk_id, text="연차 15일을 부여한다"),
            _LLMSpan(sid="s2", chunk_id=c_con.chunk_id, text="연차 11일을 부여한다"),
        ],
        proof_groups=[["s1", "s2"]],
        a7_same_scope=False,
        a7_same_scope_reason="정규직과 계약직으로 적용 대상이 다름",
    )
    rec_a3, reason_a3 = _ground_and_assemble("Q0002", slot_disjoint, reclass_item, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert reason_a3 is None and rec_a3 is not None
    assert rec_a3["archetype"] == "A3"
    assert rec_a3["expected_state"] == "ANSWERABLE"
    assert any("범위분리(A7->A3)" in c for c in rec_a3["scope"]["conditions"])

    # Case C: True same-scope conflict (정규직 in R01 vs 정규직 in R03) WITHOUT reason -> DROPPED
    slot_same = CandidateSlot("A7", "R01", c_reg.chunk_id, "quantity_time", [c_reg.chunk_id, c_rev.chunk_id])
    no_reason = bad_conflict.model_copy(
        update={
            "spans": [
                _LLMSpan(sid="s1", chunk_id=c_reg.chunk_id, text="연차 15일을 부여한다"),
                _LLMSpan(sid="s2", chunk_id=c_rev.chunk_id, text="연차 17일을 부여한다"),
            ],
            "nuggets": [
                _LLMNugget(nid="n1", kind="value", value="15", unit="일", span_ids=["s1"]),
                _LLMNugget(nid="n2", kind="value", value="17", unit="일", span_ids=["s2"]),
            ],
            "a7_same_scope": True,
            "a7_same_scope_reason": "",
        }
    )
    rec_nr, reason_nr = _ground_and_assemble("Q0003", slot_same, no_reason, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec_nr is None and reason_nr == "a7_missing_same_scope_reason"

    # Case D: True same-scope conflict WITH reason -> ACCEPTED and reason recorded in scope.conditions
    valid_a7 = no_reason.model_copy(update={"a7_same_scope_reason": "두 문서 모두 정규직 근속 1년 이상 기본 연차를 규정함"})
    rec_ok, reason_ok = _ground_and_assemble("Q0004", slot_same, valid_a7, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert reason_ok is None and rec_ok is not None
    assert rec_ok["archetype"] == "A7"
    assert rec_ok["expected_state"] == "CONFLICTING_SOURCES"
    assert any("동일범위근거:" in c for c in rec_ok["scope"]["conditions"])


def test_bridge_graph_skips_disjoint_doc_scope_tension_edges():
    c1 = ChunkRec("R01:p001:001", "R01", "인사규정(정규직)", 1, 1, "paragraph", ("연차유급휴가",), "근속 1년 이상 직원은 기본 연차유급휴가 15일을 부여한다.")
    c2 = ChunkRec("R02:p001:001", "R02", "인사규정(계약직)", 1, 1, "paragraph", ("연차유급휴가",), "근속 1년 이상 직원은 기본 연차유급휴가 11일을 부여한다.")
    c3 = ChunkRec("R03:p001:001", "R03", "인사규정(정규직,계약직)", 1, 1, "paragraph", ("연차유급휴가",), "근속 1년 이상 직원은 기본 연차유급휴가 17일을 부여한다.")
    chunks = [c1, c2, c3]
    anchors = detect_anchors(chunks)
    graph = build_bridge_graph(chunks, anchors)

    t_c1_c2 = [e for e in graph.get(c1.chunk_id, []) if e.dst == c2.chunk_id and e.edge_type == "tension"]
    t_c1_c3 = [e for e in graph.get(c1.chunk_id, []) if e.dst == c3.chunk_id and e.edge_type == "tension"]
    assert not t_c1_c2, "Disjoint doc scopes (정규직 vs 계약직) must not produce a tension edge"
    assert t_c1_c3, "Overlapping doc scopes (정규직 vs 정규직,계약직) should still produce a tension edge"


def test_a6_rejects_illustrative_example_lists():
    assert is_illustrative_list("예시) 복리후생 항목: 건강검진, 학자금") is True
    assert is_illustrative_list("지원 항목은 항공료, 이사비 등이 포함된다.") is True
    assert is_illustrative_list("유급 경조휴가 대상은 총 4개(본인결혼, 자녀출산, 부모상, 조부모상)에 한함.") is False

    c_ex = ChunkRec("H01:p001:001", "H01", "복리후생", 1, 1, "paragraph", ("지원",), "예시) 지원 대상은 건강검진, 학자금, 경조금 등이다.")
    c_cl = ChunkRec("H01:p001:002", "H01", "복리후생", 1, 2, "paragraph", ("경조",), "유급 경조휴가 대상은 총 4개(본인결혼, 자녀출산, 부모상, 조부모상)에 한함.")
    chunks_by_id = {c_ex.chunk_id: c_ex, c_cl.chunk_id: c_cl}
    bm25 = BM25Index([c_ex, c_cl])

    # Illustrative example list -> DROPPED even if LLM claims exhaustive=True
    slot_ex = CandidateSlot("A6", "H01", c_ex.chunk_id, "closure_list", [c_ex.chunk_id])
    ex_item = _LLMGeneratedItem(
        question="어학비 지원도 복리후생 대상에 해당하나요?",
        scope=_LLMScope(subject="어학비", predicate="복리후생 대상 여부"),
        expected_state="LCWA_NEGATIVE",
        reference_answer="불가합니다.",
        nuggets=[_LLMNugget(nid="n1", kind="state", value="DISALLOWED", polarity="neg", span_ids=["s1"])],
        spans=[_LLMSpan(sid="s1", chunk_id=c_ex.chunk_id, text="예시) 지원 대상은 건강검진, 학자금, 경조금 등이다.")],
        proof_groups=[["s1"]],
        a6_is_exhaustive_list=True,
    )
    rec_ex, reason_ex = _ground_and_assemble("Q0010", slot_ex, ex_item, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec_ex is None and reason_ex == "a6_illustrative_list"

    # LLM flags a6_is_exhaustive_list=False -> DROPPED
    slot_cl = CandidateSlot("A6", "H01", c_cl.chunk_id, "closure_list", [c_cl.chunk_id])
    non_ex_item = ex_item.model_copy(
        update={
            "spans": [_LLMSpan(sid="s1", chunk_id=c_cl.chunk_id, text="유급 경조휴가 대상은 총 4개(본인결혼, 자녀출산, 부모상, 조부모상)에 한함.")],
            "a6_is_exhaustive_list": False,
        }
    )
    rec_ne, reason_ne = _ground_and_assemble("Q0011", slot_cl, non_ex_item, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec_ne is None and reason_ne == "a6_non_exhaustive_by_llm"

    # True closed list with a6_is_exhaustive_list=True -> ACCEPTED
    ok_item = non_ex_item.model_copy(update={"a6_is_exhaustive_list": True})
    rec_ok, reason_ok = _ground_and_assemble("Q0012", slot_cl, ok_item, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert reason_ok is None and rec_ok is not None
    assert rec_ok["archetype"] == "A6" and rec_ok["expected_state"] == "LCWA_NEGATIVE"


def test_spec_ko_embedded_and_a2_entity_leak_guard_and_a7_reason_guard():
    # 1) Shared SPEC_KO from nugget_spec is embedded verbatim in generator system prompt
    assert SPEC_KO in _GEN_SYS

    # 2) A2 answer entity leakage into question is detected & rejected
    c_hier = ChunkRec(
        "H01:p001:002",
        "H01",
        "취업규칙",
        1,
        1,
        "paragraph",
        ("특별휴가",),
        "특별휴가에 속하는 유형: 출산휴가, 배우자출산휴가. 특별휴가는 유급으로 처리한다.",
    )
    chunks_by_id = {c_hier.chunk_id: c_hier}
    bm25 = BM25Index([c_hier])
    slot_a2 = CandidateSlot("A2", "H01", c_hier.chunk_id, "hierarchy", [c_hier.chunk_id])

    leaked_a2 = _LLMGeneratedItem(
        question="특별휴가에 속하는 출산휴가는 어떤 휴가 범주에 들어가나요?",
        scope=_LLMScope(subject="출산휴가", predicate="상위 범주"),
        expected_state="ANSWERABLE",
        reference_answer="특별휴가입니다.",
        nuggets=[_LLMNugget(nid="n1", kind="entity", value="특별휴가", vital=True, span_ids=["s1"])],
        spans=[_LLMSpan(sid="s1", chunk_id=c_hier.chunk_id, text="특별휴가에 속하는 유형: 출산휴가")],
        proof_groups=[["s1"]],
    )
    assert _a2_leaked_entities(leaked_a2.question, [n.model_dump() for n in leaked_a2.nuggets]) == ["특별휴가"]
    rec_leak, r_leak = _ground_and_assemble("Q0020", slot_a2, leaked_a2, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec_leak is None and r_leak == "a2_answer_entity_in_question"

    # Properly masked A2 (parent category name omitted from question) passes
    masked_a2 = leaked_a2.model_copy(
        update={"question": "출산휴가와 배우자출산휴가는 취업규칙상 어떤 상위 휴가 범주로 분류되나요?"}
    )
    rec_ok, r_ok = _ground_and_assemble("Q0021", slot_a2, masked_a2, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert r_ok is None and rec_ok is not None and rec_ok["archetype"] == "A2"

    # 3) A7 self-contradictory reason ("서로 다른 시스템에 대해 대조") is rejected even if doc_title has no paren tags
    c_a = ChunkRec("X01:p001:001", "X01", "업무가이드_1", 1, 1, "paragraph", ("조치",), "발동 시 2분간 단일가매매 실시")
    c_b = ChunkRec("X02:p001:001", "X02", "업무가이드_2", 1, 1, "paragraph", ("조치",), "발동 시 2분간 거래정지 실시")
    slot_a7 = CandidateSlot("A7", "X01", c_a.chunk_id, "quantity_time", [c_a.chunk_id, c_b.chunk_id])
    bad_reason = _LLMGeneratedItem(
        question="발동 시 조치가 서로 다른가요?",
        scope=_LLMScope(subject="조치", predicate="발동 조치"),
        expected_state="CONFLICTING_SOURCES",
        reference_answer="단일가매매와 거래정지로 다릅니다.",
        nuggets=[
            _LLMNugget(nid="n1", kind="entity", value="단일가매매", span_ids=["s1"]),
            _LLMNugget(nid="n2", kind="entity", value="거래정지", span_ids=["s2"]),
        ],
        spans=[
            _LLMSpan(sid="s1", chunk_id=c_a.chunk_id, text="2분간 단일가매매 실시"),
            _LLMSpan(sid="s2", chunk_id=c_b.chunk_id, text="2분간 거래정지 실시"),
        ],
        proof_groups=[["s1", "s2"]],
        a7_same_scope=True,
        a7_same_scope_reason="동일한 제도를 서로 다른 시스템에 대해 대조하는 범위다.",
    )
    rec_br, r_br = _ground_and_assemble(
        "Q0022", slot_a7, bad_reason, {c_a.chunk_id: c_a, c_b.chunk_id: c_b}, model_tag="m", prompt_sha1="h", bm25=bm25
    )
    assert rec_br is None and r_br == "a7_different_scope_in_reason"

    # 4) Disjoint doc-title scopes caught even when one chunk has a comparison footnote mentioning the other tag
    c_reg = ChunkRec("R01:p001:001", "R01", "인사규정(정규직)", 1, 1, "paragraph", ("연차",), "연차 15일 부여")
    c_con = ChunkRec("R02:p001:001", "R02", "인사규정(계약직)", 1, 1, "paragraph", ("연차",), "연차 11일 부여 (참고: 정규직은 15일)")
    assert _has_disjoint_doc_scopes(c_reg, c_con) is True


def test_a2_rejects_tautological_pseudo_category_and_ungrounded_entity():
    c_ord = ChunkRec(
        "H01:p002:001",
        "H01",
        "휴가규정",
        2,
        1,
        "paragraph",
        ("특별휴가",),
        "출산휴가와 병가는 사전 변경 신청이 불가능하며 취소 후 재신청해야 한다.",
    )
    chunks_by_id = {c_ord.chunk_id: c_ord}
    bm25 = BM25Index([c_ord])
    slot_a2 = CandidateSlot("A2", "H01", c_ord.chunk_id, "hierarchy", [c_ord.chunk_id])

    # Tautology / pseudo-category restating the question ("변경 신청이 불가능한 휴가")
    taut = _LLMGeneratedItem(
        question="출산휴가와 병가처럼 사전 변경 신청이 안 되는 휴가들은 어느 범주에 속하나요?",
        scope=_LLMScope(subject="출산휴가·병가", predicate="범주"),
        expected_state="ANSWERABLE",
        reference_answer="변경 신청이 불가능한 휴가입니다.",
        nuggets=[_LLMNugget(nid="n1", kind="entity", value="변경이 불가능한 휴가", vital=True, span_ids=["s1"])],
        spans=[_LLMSpan(sid="s1", chunk_id=c_ord.chunk_id, text="출산휴가와 병가는 사전 변경 신청이 불가능하며")],
        proof_groups=[["s1"]],
    )
    rec, reason = _ground_and_assemble("Q0030", slot_a2, taut, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec is None and reason in ("a2_pseudo_category_entity", "a2_entity_restates_question")

    # Invented category not present anywhere in source chunk or section_path
    invented = taut.model_copy(
        update={
            "question": "출산휴가는 사규상 어떤 상위 휴가군에 들어가나요?",
            "nuggets": [_LLMNugget(nid="n1", kind="entity", value="장기보상군", vital=True, span_ids=["s1"])],
        }
    )
    rec2, reason2 = _ground_and_assemble("Q0031", slot_a2, invented, chunks_by_id, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec2 is None and reason2 == "a2_entity_not_explicit_in_source"


def test_nugget_format_validator_and_one_shot_retry_and_question_cap(monkeypatch, tmp_path):
    # Direct SPEC_KO format checks
    assert validate_nugget_format({"kind": "value", "value": "0.015"}) is None
    assert validate_nugget_format({"kind": "value", "value": "ELW"}) is not None
    assert validate_nugget_format({"kind": "count", "value": "4"}) is None
    assert validate_nugget_format({"kind": "count", "value": "4개"}) is not None
    assert validate_nugget_format({"kind": "time", "value": "08:00-08:50"}) is None
    assert validate_nugget_format({"kind": "time", "value": "20시10분이후"}) is not None
    assert validate_nugget_format({"kind": "date", "value": "2026-01-01"}) is None
    assert validate_nugget_format({"kind": "date", "value": "25.03.04"}) is not None
    assert validate_nugget_format({"kind": "state", "value": "DISALLOWED"}) is None
    assert validate_nugget_format({"kind": "state", "value": "불가"}) is not None
    assert validate_nugget_format({"kind": "entity", "value": "체결X"}) is not None
    assert validate_nugget_format({"kind": "step", "value": "주문접수"}) is None
    assert validate_nugget_format({"kind": "step", "value": "이것은 열다섯 글자를 초과하는 매우 긴 단계 설명입니다."}) is not None

    # 1-2 vital nugget cap for A1 (rejected) vs A3/A5 (exempt)
    c1 = ChunkRec("H01:p001:001", "H01", "사규", 1, 1, "paragraph", ("기준",), "연차 15일, 경조금 100만원, 휴가 5일 부여한다.")
    c_map = {c1.chunk_id: c1}
    bm25 = BM25Index([c1])
    many_nugs = [
        _LLMNugget(nid="n1", kind="value", value="15", unit="일", span_ids=["s1"]),
        _LLMNugget(nid="n2", kind="value", value="100", unit="만원", span_ids=["s1"]),
        _LLMNugget(nid="n3", kind="value", value="5", unit="일", span_ids=["s1"]),
    ]
    item_many = _LLMGeneratedItem(
        question="연차와 경조금과 휴가 일수는 각각 얼마인가요?",
        scope=_LLMScope(subject="직원", predicate="기준"),
        expected_state="ANSWERABLE",
        reference_answer="15일, 100만원, 5일",
        nuggets=many_nugs,
        spans=[_LLMSpan(sid="s1", chunk_id=c1.chunk_id, text="연차 15일, 경조금 100만원, 휴가 5일")],
        proof_groups=[["s1"]],
    )
    rec_a1, r_a1 = _ground_and_assemble("Q0040", CandidateSlot("A1", "H01", c1.chunk_id, "quantity_time", [c1.chunk_id]), item_many, c_map, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert rec_a1 is None and r_a1 == "too_many_vital_nuggets"
    rec_a3, r_a3 = _ground_and_assemble("Q0041", CandidateSlot("A3", "H01", c1.chunk_id, "quantity_time", [c1.chunk_id]), item_many, c_map, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert r_a3 is None and rec_a3 is not None and rec_a3["archetype"] == "A3"
    rec_a5, r_a5 = _ground_and_assemble("Q0042", CandidateSlot("A5", "H01", c1.chunk_id, "closure_list", [c1.chunk_id]), item_many, c_map, model_tag="m", prompt_sha1="h", bm25=bm25)
    assert r_a5 is None and rec_a5 is not None and rec_a5["archetype"] == "A5"

    # End-to-end 1-shot retry on format error (value='BAD_TEXT' -> fixed to '15' on retry)
    raw = _build_hr_corpus_db(tmp_path)

    class _RetryFormatLLM(_FakeGeneratorLLM):
        def __init__(self):
            super().__init__()
            self.saw_retry = False

        def complete_json(self, system: str, user: str, model, **kwargs):
            if "[다시 쓰기 요청]" in user:
                self.saw_retry = True
                return super().complete_json(system, user, model, **kwargs)
            res = super().complete_json(system, user, model, **kwargs)
            if self.calls == 1 and res.nuggets:
                # Inject a SPEC_KO violation on first call: kind='value' with non-numeric text
                res.nuggets[0].kind = "value"
                res.nuggets[0].value = "NON_NUMERIC"
            return res

    retry_llm = _RetryFormatLLM()
    monkeypatch.setattr(gen_mod, "get_role_llm", lambda role: retry_llm)
    out_jsonl = tmp_path / "retry_candidates.jsonl"
    stats = generate(raw, out_jsonl, target=1, seed=0, max_candidates=4)
    assert retry_llm.saw_retry is True
    assert stats["generated"] == 4
