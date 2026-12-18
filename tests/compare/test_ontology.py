"""Tests for kms.compare.ontology (E7)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import kms.compare.ontology as cmp_onto
import kms.llm
from kms.compare.ontology import (
    OUTPUT_FILENAME,
    QualitativeAnalysis,
    QualitativeFinding,
    build,
    compare_ontologies,
)
from kms.models import ClaimCandidate, EntityRef, Evidence, OntoClass, OntoProperty, TBox
from kms.store.db import connect, save_tbox
from kms.store.gatekeeper import ingest_claim
from kms.v2.upper import upper_tbox


def _populate_docs(conn, docs: list[tuple[str, str, list[tuple[str, str]]]]) -> None:
    for doc_id, title, chunks in docs:
        conn.execute(
            "INSERT INTO document(doc_id, title, filename, path, doc_type, topic, sha256, page_count) "
            "VALUES (?, ?, ?, ?, '매뉴얼', ?, ?, 1)",
            (doc_id, title, f"{doc_id}.pdf", f"/tmp/{doc_id}.pdf", title, "0" * 64),
        )
        pos = 0
        for seq, (kind, text) in enumerate(chunks, 1):
            conn.execute(
                "INSERT INTO chunk(chunk_id, doc_id, page, seq, kind, section_path, text, char_start, char_end, source) "
                "VALUES (?, ?, 1, ?, ?, '[]', ?, ?, ?, 'text')",
                (f"{doc_id}:p001:{seq:03d}", doc_id, seq, kind, text, pos, pos + len(text)),
            )
            pos += len(text) + 1


def _make_v1_db(path: Path, *, inject_oc_violation: bool = False) -> Path:
    conn = connect(path, reset=True)
    classes = [
        OntoClass(class_id="DomainConcept", label_ko="업무개념", parent_id=None, definition="루트", origin="seed"),
        OntoClass(class_id="Market", label_ko="시장", parent_id="DomainConcept", definition="시장", origin="seed"),
        OntoClass(class_id="Exchange", label_ko="거래소", parent_id="Market", definition="거래소", origin="seed"),
        OntoClass(class_id="TradingSession", label_ko="매매시간대", parent_id="DomainConcept", definition="시간대", origin="seed"),
        OntoClass(class_id="Fee", label_ko="수수료", parent_id="DomainConcept", definition="수수료", origin="induced"),
        OntoClass(class_id="Channel", label_ko="거래채널", parent_id="DomainConcept", definition="채널", rigidity="anti-rigid", origin="seed"),
        OntoClass(class_id="UnusedClass", label_ko="미사용클래스", parent_id="DomainConcept", definition="빈 클래스", origin="induced"),
    ]
    if inject_oc_violation:
        classes.append(
            OntoClass(class_id="BadRigid", label_ko="위반클래스", parent_id="Channel", definition="위반", rigidity="rigid", origin="induced")
        )
    props = [
        OntoProperty(prop_id="hasSession", label_ko="매매시간대", kind="object", domain="Market", range="TradingSession", definition="세션", origin="seed"),
        OntoProperty(prop_id="startTime", label_ko="시작시각", kind="datatype", domain="TradingSession", range="xsd:time", functional=True, definition="시작", origin="seed"),
        OntoProperty(prop_id="rate", label_ko="요율", kind="datatype", domain="Fee", range="xsd:decimal", functional=True, definition="요율", origin="induced"),
        OntoProperty(prop_id="unusedProp", label_ko="미사용속성", kind="datatype", domain="DomainConcept", range="xsd:string", definition="미사용", origin="induced"),
    ]
    save_tbox(conn, TBox(classes=classes, properties=props))

    _populate_docs(conn, [
        ("D01", "KRX 매매제도", [
            ("paragraph", "KRX 정규시장 매매시간은 09:00~15:30이며 온라인 수수료는 0.015%이다."),
            ("paragraph", "KRX 전용 단서 조항: 공휴일은 휴장한다."),
        ]),
        ("D02", "NXT 매매제도", [
            ("paragraph", "NXT 프리마켓 매매시간은 08:00~08:50이다."),
        ]),
    ])

    for cand in [
        ClaimCandidate(
            subject=EntityRef(label="KRX", class_id="Exchange"),
            prop_id="hasSession",
            object=EntityRef(label="KRX 정규장", class_id="TradingSession"),
            evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규시장 매매시간은 09:00~15:30"),
        ),
        ClaimCandidate(
            subject=EntityRef(label="KRX 정규장", class_id="TradingSession"),
            prop_id="startTime",
            value_text="09:00",
            evidence=Evidence(chunk_id="D01:p001:001", quote="매매시간은 09:00~15:30"),
        ),
        ClaimCandidate(
            subject=EntityRef(label="KRX 수수료", class_id="Fee"),
            prop_id="rate",
            value_num=0.015,
            value_text="0.015",
            unit="%",
            evidence=Evidence(chunk_id="D01:p001:001", quote="온라인 수수료는 0.015%이다"),
        ),
        ClaimCandidate(
            subject=EntityRef(label="NXT 프리마켓", class_id="TradingSession"),
            prop_id="startTime",
            value_text="08:00",
            evidence=Evidence(chunk_id="D02:p001:001", quote="NXT 프리마켓 매매시간은 08:00~08:50"),
        ),
    ]:
        d = ingest_claim(conn, cand)
        assert d.route == "NEW", d
    conn.close()
    return path


def _make_v2_db(path: Path) -> Path:
    conn = connect(path, reset=True)
    base = upper_tbox()
    extra_classes = [
        OntoClass(class_id="Exchange", label_ko="거래소", parent_id="Agent", definition="거래소", origin="induced"),
        OntoClass(class_id="TradingSession", label_ko="매매시간대", parent_id="Schedule", definition="시간대", origin="induced"),
        OntoClass(class_id="FeeRate", label_ko="수수료율", parent_id="Quantity", definition="수수료율", origin="induced"),
    ]
    tb = TBox(classes=base.classes + extra_classes, properties=base.properties)
    save_tbox(conn, tb)
    conn.execute(
        "INSERT INTO pipeline_run(stage, started_at, finished_at, status, stats_json) VALUES ('tbox', datetime('now'), datetime('now'), 'OK', ?)",
        (json.dumps({"version": "v2", "approval": "AUTO", "domain_hint": "증권 매매 업무"}, ensure_ascii=False),),
    )

    _populate_docs(conn, [
        ("D01", "KRX 매매제도", [
            ("paragraph", "KRX 정규시장 매매시간은 09:00~15:30이며 온라인 수수료는 0.015%이다."),
            ("paragraph", "KRX 전용 단서 조항: 공휴일은 휴장한다."),
        ]),
        ("D02", "NXT 매매제도", [
            ("paragraph", "NXT 프리마켓 매매시간은 08:00~08:50이다."),
        ]),
    ])

    for cand in [
        ClaimCandidate(
            subject=EntityRef(label="KRX", class_id="Exchange"),
            prop_id="hasSchedule",
            object=EntityRef(label="KRX 정규장", class_id="TradingSession"),
            evidence=Evidence(chunk_id="D01:p001:001", quote="KRX 정규시장 매매시간은 09:00~15:30"),
        ),
        ClaimCandidate(
            subject=EntityRef(label="KRX 정규장", class_id="TradingSession"),
            prop_id="startTime",
            value_text="09:00",
            evidence=Evidence(chunk_id="D01:p001:001", quote="09:00~15:30"),
        ),
        ClaimCandidate(
            subject=EntityRef(label="KRX 온라인 수수료", class_id="FeeRate"),
            prop_id="value",
            value_num=0.015,
            value_text="0.015",
            unit="%",
            evidence=Evidence(chunk_id="D01:p001:001", quote="수수료는 0.015%"),
        ),
        # v2-only claim in D01 chunk 2 (no v1 claim here)
        ClaimCandidate(
            subject=EntityRef(label="공휴일 휴장", class_id="Condition"),
            prop_id="description",
            value_text="공휴일은 휴장한다",
            evidence=Evidence(chunk_id="D01:p001:002", quote="공휴일은 휴장한다"),
        ),
    ]:
        d = ingest_claim(conn, cand)
        assert d.route == "NEW", d
    conn.close()
    return path


class _FakeLLM:
    def __init__(self, result: QualitativeAnalysis | Exception):
        self.result = result
        self.offline = False
        self.calls = 0
        self.s = type("S", (), {"model": "fake-sonnet"})()

    def complete_json(self, system: str, user: str, model, **kwargs):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return model.model_validate(self.result.model_dump())


def _sample_llm_analysis() -> QualitativeAnalysis:
    return QualitativeAnalysis(
        summary="v2는 상위 온톨로지 기반의 도메인 중립 구조를 확보했고, v1은 금융 시드 중심의 정밀 구조를 가진다.",
        findings=[
            QualitativeFinding(
                id=f"F{i}",
                topic=f"비교 항목 {i}",
                advantage=f"장점 설명 {i}",
                weakness=f"약점 설명 {i}",
                evidence_example=f"근거 예시 {i}: TradingSession / FeeRate",
            )
            for i in range(1, 7)
        ],
    )


def test_build_ontology_comparison_and_schema_parity(monkeypatch, tmp_path):
    v1_db = _make_v1_db(tmp_path / "v1_full" / "kms.db")
    v2_db = _make_v2_db(tmp_path / "v2_full" / "kms.db")

    # Make source DBs read-only (0o444) to prove mode=ro never attempts to write
    os.chmod(v1_db, 0o444)
    os.chmod(v2_db, 0o444)
    try:
        fake = _FakeLLM(_sample_llm_analysis())
        monkeypatch.setattr(cmp_onto, "get_llm", lambda: fake)

        out_dir = tmp_path / "compare"
        written = build(out_dir)  # auto-discovers v1_full & v2_full under tmp_path
        assert written == out_dir / OUTPUT_FILENAME
        assert written.exists()
        assert fake.calls == 1

        data = json.loads(written.read_text(encoding="utf-8"))

        # Schema parity against committed sample JSON
        sample_path = Path(__file__).resolve().parents[2] / "out" / "compare" / "schema" / "ontology.sample.json"
        sample = json.loads(sample_path.read_text(encoding="utf-8"))
        assert set(data.keys()) == set(sample.keys())
        assert set(data["systems"]["v1"].keys()) == set(sample["systems"]["v1"].keys())
        assert set(data["systems"]["v1"]["metrics"].keys()) == set(sample["systems"]["v1"]["metrics"].keys())
        assert set(data["alignment"].keys()) == set(sample["alignment"].keys())
        assert set(data["coverage"].keys()) == set(sample["coverage"].keys())
        assert set(data["analysis"].keys()) == set(sample["analysis"].keys())

        # Per-system structure & origin classification (seed / upper / induced)
        v1 = data["systems"]["v1"]
        v2 = data["systems"]["v2"]
        assert v1["root_class_id"] == "DomainConcept"
        assert v2["root_class_id"] == "Concept"
        assert v2["domain_hint"] == "증권 매매 업무"
        assert v2["approval"] == "AUTO"

        assert v1["metrics"]["origin_counts"] == {"seed": 5, "upper": 0, "induced": 2}
        assert v2["metrics"]["origin_counts"] == {"seed": 0, "upper": 13, "induced": 3}
        assert v1["metrics"]["max_depth"] == 2
        assert v2["metrics"]["max_depth"] == 2
        assert v1["metrics"]["ontoclean_violations"] == 0
        assert v2["metrics"]["ontoclean_violations"] == 0
        assert v1["metrics"]["unused_property_count"] == 1
        assert v1["metrics"]["empty_class_count"] >= 1
        assert v1["class_tree"][0]["class_id"] == "DomainConcept"
        assert v2["class_tree"][0]["class_id"] == "Concept"

        # Alignment: D01 chunk 1 overlaps between v1 and v2; D02 chunk 1 is v1-only; D01 chunk 2 is v2-only
        align = data["alignment"]
        assert align["source_system"] == "v1"
        assert align["target_system"] == "v2"
        assert align["summary"]["total_source_claims"] == 4
        assert align["summary"]["matched_source_claims"] == 3  # 3 in D01:001, 0 in D02:001
        by_src = {r["source_class"]: r for r in align["by_source_class"]}
        assert by_src["Fee"]["top_targets"][0]["target_class"] == "FeeRate"
        assert by_src["Fee"]["top_targets"][0]["target_upper"] == "Quantity"
        assert by_src["Fee"]["top_targets"][0]["ratio"] == 1.0
        assert by_src["Exchange"]["top_targets"][0]["target_class"] in {"Exchange", "TradingSession"}
        assert len(align["links"]) >= 3

        # Coverage: both directions + per-document
        cov = data["coverage"]
        assert cov["overall"]["v1->v2"]["covered_claims"] == 3
        assert cov["overall"]["v1->v2"]["total_claims"] == 4
        assert cov["overall"]["v1->v2"]["claim_ratio"] == 0.75
        assert cov["overall"]["v2->v1"]["covered_claims"] == 3
        assert cov["overall"]["v2->v1"]["total_claims"] == 4
        assert cov["overall"]["v2->v1"]["claim_ratio"] == 0.75
        assert cov["chunk_overlap"] == {"shared_chunks": 1, "source_only_chunks": 1, "target_only_chunks": 1}

        by_doc = {d["doc_id"]: d for d in cov["by_document"]}
        assert by_doc["D01"]["pairs"]["v1->v2"]["claim_ratio"] == 1.0
        assert by_doc["D01"]["pairs"]["v2->v1"]["claim_ratio"] == 0.75
        assert by_doc["D02"]["pairs"]["v1->v2"]["claim_ratio"] == 0.0

        # Qualitative analysis from LLM
        assert data["analysis"]["source"] == "llm"
        assert 5 <= len(data["analysis"]["findings"]) <= 8
        assert all(
            {"id", "topic", "advantage", "weakness", "evidence_example"} <= set(f.keys())
            for f in data["analysis"]["findings"]
        )
    finally:
        os.chmod(v1_db, 0o644)
        os.chmod(v2_db, 0o644)


def test_ontoclean_violation_detection_and_offline_fallback(monkeypatch, tmp_path):
    v1_db = _make_v1_db(tmp_path / "v1.db", inject_oc_violation=True)
    v2_db = _make_v2_db(tmp_path / "v2.db")

    monkeypatch.setenv("KMS_LLM_PROVIDER", "offline")
    monkeypatch.setattr(kms.llm, "_llm", None)

    report = compare_ontologies({"v1": v1_db, "v2": v2_db}, use_llm=True)
    assert report["systems"]["v1"]["metrics"]["ontoclean_violations"] == 1
    assert report["systems"]["v1"]["metrics"]["ontoclean_violation_items"] == ["BadRigid ⊂ Channel"]
    assert report["analysis"]["source"] == "fallback"
    assert len(report["analysis"]["findings"]) == 5


def test_llm_error_falls_back_cleanly(monkeypatch, tmp_path):
    v1_db = _make_v1_db(tmp_path / "v1.db")
    v2_db = _make_v2_db(tmp_path / "v2.db")
    monkeypatch.setattr(cmp_onto, "get_llm", lambda: _FakeLLM(RuntimeError("api down")))

    report = compare_ontologies({"v1": v1_db, "v2": v2_db}, use_llm=True)
    assert report["analysis"]["source"] == "fallback"
    assert len(report["analysis"]["findings"]) == 5


def test_three_systems_extensibility(tmp_path):
    v1_db = _make_v1_db(tmp_path / "v1.db")
    v2_db = _make_v2_db(tmp_path / "v2.db")
    co_db = _make_v2_db(tmp_path / "company.db")

    report = compare_ontologies(
        {"v1": v1_db, "v2": v2_db, "company": co_db},
        labels={"company": "사내 시스템"},
        use_llm=False,
    )
    assert report["system_order"] == ["v1", "v2", "company"]
    assert set(report["systems"].keys()) == {"v1", "v2", "company"}
    assert report["systems"]["company"]["label"] == "사내 시스템"
    for doc in report["coverage"]["by_document"]:
        assert set(doc["systems"].keys()) == {"v1", "v2", "company"}
