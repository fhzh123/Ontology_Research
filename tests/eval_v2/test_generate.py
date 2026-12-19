"""Tests for OntoBench-Gen (kms/eval_v2/generate.py) — domain-neutral & firewalled."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import kms.eval_v2.generate as gen_mod
from kms.eval_v2.corpus import build_raw_corpus
from kms.eval_v2.generate import (
    ARCHETYPES,
    BM25Index,
    ChunkRec,
    _LLMGeneratedItem,
    _LLMScope,
    _LLMSpan,
    _LLMNugget,
    build_bridge_graph,
    compute_target,
    detect_anchors,
    generate,
    load_corpus_chunks,
    locate_span,
    plan_archetype_quotas,
    plan_doc_quotas,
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
            assert rec["neg_certificate"] == []
        else:
            assert len(rec["spans"]) >= 1
            assert len(rec["nuggets"]) >= 1
            assert rec["neg_certificate"] == []

        for n in rec["nuggets"]:
            assert all(sid in sids for sid in n["span_ids"])
        for pg in rec["proof_groups"]:
            assert all(sid in sids for sid in pg)
