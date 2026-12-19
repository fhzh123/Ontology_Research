"""Contract-shaped fake data for the EVAL2 report pages (used until out/eval2 has real files). Owner: Engineer_1 (t4y).

Everything here is invented to match TASKS/EVAL2.md formats; the pages print an "예시 데이터" banner whenever it is used.
"""
from __future__ import annotations

import hashlib
import random

DOC_CHUNKS = {"D01": 203, "D02": 124, "D03": 389, "D04": 199, "D05": 54, "D06": 61, "D07": 193, "D08": 41, "D09": 29, "D10": 4}
ARCH_FINAL = {"A1": 18, "A2": 8, "A3": 16, "A4": 10, "A5": 12, "A6": 12, "A7": 10, "A8": 14}
DOC_FINAL = {"D01": 14, "D02": 11, "D03": 19, "D04": 13, "D05": 6, "D06": 5, "D07": 14, "D08": 8, "D09": 6, "D10": 4}
TIER_FINAL = {1: 12, 2: 35, 3: 53}

CHUNK_1 = ("|구분|프리마켓|메인마켓|애프터마켓|\n|---|---|---|---|\n"
           "|거래시간|08:00 ~ 08:50|09:00 ~ 15:20|15:30 ~ 20:00|\n"
           "|주문 접수|07:30 ~|08:00 ~|15:30 ~|")
CHUNK_2 = ("※ 유의사항<br>시스템 점검일에는 프리마켓과 애프터마켓이 열리지 않습니다.<br>"
           "점검일은 거래소 공지로 사전 안내합니다.")


def _span(sid, chunk_id, text, chunk_text):
    i = chunk_text.index(text)
    d, p = chunk_id.split(":")[0], int(chunk_id.split(":")[1][1:])
    return {"sid": sid, "chunk_id": chunk_id, "doc_id": d, "page": p, "start": i, "end": i + len(text), "text": text,
            "sha1": hashlib.sha1(text.encode()).hexdigest()[:12]}


def specimen() -> dict:
    s1 = _span("s1", "D02:p003:004", "08:00 ~ 08:50", CHUNK_1)
    s2 = _span("s2", "D02:p005:009", "시스템 점검일에는 프리마켓과 애프터마켓이 열리지 않습니다", CHUNK_2)
    return {
        "qid": "Q0017", "archetype": "A3",
        "question": "시스템 점검일이 아닌 평일에 NXT 프리마켓 거래는 몇 시부터 몇 시까지 할 수 있나요?",
        "scope": {"subject": "NXT 프리마켓", "predicate": "거래시간", "as_of": None, "conditions": ["시스템 점검일 제외"]},
        "expected_state": "ANSWERABLE",
        "reference_answer": "점검일을 제외한 평일 08:00부터 08:50까지입니다.",
        "nuggets": [
            {"nid": "n1", "kind": "time", "value": "08:00~08:50", "unit": "KST", "comparator": "range", "polarity": "pos", "vital": True, "span_ids": ["s1"]},
            {"nid": "n2", "kind": "state", "value": "점검일에는 열리지 않음", "unit": None, "comparator": None, "polarity": "neg", "vital": True, "span_ids": ["s2"]},
        ],
        "spans": [s1, s2], "proof_groups": [["s1", "s2"]], "neg_certificate": [],
        "gen": {"model": "openai:gpt-5.1", "anchor_type": "시간 스팬 + 예외 표지", "anchor_chunk": "D02:p003:004", "prompt_sha1": "e41c09ab7d"},
        "tier": 3, "sni": 1.0, "qc": {"g1": True, "g2": True, "g3": None, "g4": True, "g5": "pending"},
        "_chunks": {"D02:p003:004": CHUNK_1, "D02:p005:009": CHUNK_2},
    }


def specimen_qc() -> dict:
    """One qc_log.jsonl row in the shape kms/eval_v2/qc.py writes (flat log + g1..g5 flags)."""
    atom = lambda v, u=None, c="eq", pol="pos": {"value": v, "unit": u, "comparator": c, "polarity": pol}
    return {
        "qid": "Q0017", "archetype": "A3", "question": specimen()["question"], "lcs_before": 0.18, "lcs_after": 0.18,
        "derivations": [{"state": "ANSWERABLE", "nuggets": [atom("08:00~08:50", "KST", "range"), atom("점검일에는 열리지 않음", None, None, "neg")]},
                        {"state": "ANSWERABLE", "nuggets": [atom("08:00~08:50", "KST", "range"), atom("점검일에는 열리지 않음", None, None, "neg")]}],
        "roundtrip": [True, True], "bm25": ["D02:p003:004", "D02:p003:005", "D02:p004:001", "D05:p002:003", "D02:p005:002"],
        "top1": False, "ablation": {"s1": False, "s2": False}, "shortcut": False, "m0": False, "oracle": True,
        "tier": 3, "sni": 1.0, "g1": True, "g2": True, "g3": True, "g4": True, "g5": "pending", "reason": None, "selected": True,
    }


def qc_rows() -> list[dict]:
    """500 synthetic qc_log rows whose reasons use the strings qc.py really writes."""
    rng = random.Random(3)
    plan = [("G1 mismatch", 160), ("error: certificate label count mismatch", 12), ("LEAK", 17), ("invalid closure", 9),
            ("no upper-quartile near miss", 21), ("schema: nuggets: too short", 14), (None, 267)]
    reasons = [r for r, n in plan for _ in range(n)]
    rng.shuffle(reasons)
    k = reasons.index(None)
    reasons[0], reasons[k] = reasons[k], reasons[0]          # row 0 becomes the specimen, the 99 others are chosen below
    rows, chosen = [], 0
    for i, r in enumerate(reasons):
        sel = i > 0 and r is None and chosen < 99
        chosen += sel
        rows.append({"qid": f"C{i + 1:04d}", "archetype": rng.choice(list(ARCH_FINAL)), "reason": r, "selected": sel,
                     "g1": r != "G1 mismatch" and not (r or "").startswith(("schema", "error")), "g2": True, "g3": r is None, "g4": r is None, "g5": "pending"})
    rows[0] = dict(specimen_qc(), reason=None, selected=True)
    return rows


def dataset_records() -> list[dict]:
    rng = random.Random(11)
    arch = [a for a, n in ARCH_FINAL.items() for _ in range(n)]
    docs = [d for d, n in DOC_FINAL.items() for _ in range(n)]
    tiers = [t for t, n in TIER_FINAL.items() for _ in range(n)]
    for lst in (arch, docs, tiers):
        rng.shuffle(lst)
    recs = []
    for i in range(100):
        recs.append({"qid": f"Q{i + 1:04d}", "archetype": arch[i], "question": "(예시 문항)", "spans": [{"doc_id": docs[i]}],
                     "tier": tiers[i], "sni": None, "qc": {"g5": "pending"}})
    sp = specimen()
    recs[16] = {k: v for k, v in sp.items() if not k.startswith("_")}
    return recs


def manifest() -> dict:
    """dataset_manifest.json as run_qc() writes it."""
    rows = qc_rows()
    recs = dataset_records()
    gates = {g: sum(r.get(g) is True for r in rows) for g in ("g1", "g2", "g3", "g4")}
    return {
        "created_at": "2026-12-19T00:00:00+00:00", "corpus_sha256": "9894cd07" + "0" * 56, "dataset_sha256": "b27f31c8" + "0" * 56,
        "models": {"verifier_a": "anthropic:claude-haiku-5-5", "verifier_b": "openai:gpt-4.1-mini", "reader": "anthropic:claude-haiku-5-5",
                   "generator": "openai:gpt-5.1"},
        "candidates": len(rows), "target": 100, "selected": 100, "shortfall": 0, "gates": gates, "g5": "pending", "review_pending": 15,
        "schema_valid": sum(not (r["reason"] or "").startswith("schema") for r in rows),
        "documents": {d: sum(1 for x in recs if x["spans"][0]["doc_id"] == d) for d in DOC_FINAL},
        "archetypes": {a: sum(1 for x in recs if x["archetype"] == a) for a in ARCH_FINAL},
        "tiers": {str(t): sum(1 for x in recs if x["tier"] == t) for t in (1, 2, 3)},
        "archetype_targets": {"A1": 12, "A2": 14, "A3": 16, "A4": 12, "A5": 12, "A6": 12, "A7": 10, "A8": 12},
        "tier_targets": {"1": 11, "2": 33, "3": 56}, "below_minimum": [],
    }


# ── eval pipeline ────────────────────────────────────────────────────────────
def eval_cases() -> list[dict]:
    """Seven judged answers across systems/outcomes. Each: question record, run record, judged record, attribution."""
    def case(qid, arch, q, state, nug, system, regime, ans, status, cites, lat, judged, attr, to=False):
        return {"dataset": {"qid": qid, "archetype": arch, "question": q, "expected_state": state, "nuggets": nug},
                "run": {"qid": qid, "system": system, "regime": regime, "answer": ans, "status": status, "citations": cites,
                        "latency_ms": lat, "timeout": to, "error": None},
                "judged": dict({"qid": qid, "system": system, "regime": regime}, **judged),
                "attr": None if attr["cause"] == "PASS" else {"qid": qid, "system": system, "regime": regime, "archetype": arch, "expected_state": state,
                                                              "f1_flag": attr["f1_flag"], "cause": attr["cause"], "detail": {"why": attr["why"]}}}
    t = lambda nid, v, u=None, c="eq", vit=True, kind="time": {"nid": nid, "kind": kind, "value": v, "unit": u, "comparator": c, "polarity": "pos", "vital": vit, "span_ids": []}
    return [
        case("Q0012", "A1", "NXT 메인마켓의 거래시간은 몇 시부터 몇 시까지인가요?", "ANSWERABLE", [t("n1", "09:00~15:20", "KST", "range")],
             "v2", "offline", "NXT 메인마켓은 09:00에 시작해 15:20에 끝납니다.", "OK",
             [{"chunk_id": "D02:p003:004", "doc_id": "D02", "page": 3, "quote": "|거래시간|08:00 ~ 08:50|09:00 ~ 15:20|15:30 ~ 20:00|"}], 2140.0,
             {"pass": True, "decided_at": "L1", "state_pred": "ANSWERED", "state_ok": True, "vital_recall": 1.0, "nuggets": [{"nid": "n1", "verdict": "support"}],
              "unsupported_claims": 0, "citation_entails": True, "abstain_ok": None, "f1_flag": False, "notes": "시각 구간 09:00–15:20이 일치합니다."},
             {"cause": "PASS", "f1_flag": False, "why": "통과"}),
        case("Q0031", "A5", "해외주식 매도 대금을 출금할 수 있는 시점은 언제인가요?", "ANSWERABLE", [t("n1", "매도 결제일 이후", None, None, True, "text")],
             "rag", "offline", "매도한 날이 아니라 결제가 끝난 다음부터 출금할 수 있습니다.", "OK",
             [{"chunk_id": "D04:p011:002", "doc_id": "D04", "page": 11, "quote": "매도대금은 결제일 이후 출금 가능합니다."}], 3480.0,
             {"pass": True, "decided_at": "L2", "state_pred": "ANSWERED", "state_ok": True, "vital_recall": 1.0, "nuggets": [{"nid": "n1", "verdict": "support"}],
              "unsupported_claims": 0, "citation_entails": True, "abstain_ok": None, "f1_flag": False, "notes": "의역이라 L1에서 결정하지 못하고 NLI로 support 판정."},
             {"cause": "PASS", "f1_flag": False, "why": "통과"}),
        case("Q0047", "A4", "공동인증서 발급 절차를 순서대로 알려 주세요.", "ANSWERABLE", [t("n1", "본인확인 후 발급", None, None, True, "step")],
             "v2", "online", "응답 시간 초과로 근거만 제시합니다.", "PARTIAL", [], 2700.0,
             {"pass": False, "decided_at": "L2", "state_pred": "UNKNOWN", "state_ok": False, "vital_recall": 0.0, "nuggets": [{"nid": "n1", "verdict": "miss"}],
              "unsupported_claims": 0, "citation_entails": False, "abstain_ok": None, "f1_flag": False, "notes": "폴백 응답입니다."},
             {"cause": "F0", "f1_flag": False, "why": "2.7초 제한에 걸려 답이 만들어지지 않음"}, to=True),
        case("Q0058", "A1", "주권 호가 단위가 5원인 가격 구간은 어디인가요?", "ANSWERABLE", [t("n1", "2천원 이상 5천원 미만", "원", "range", True, "value")],
             "v2", "offline", "호가 단위 표에서 해당 구간을 찾지 못했습니다.", "UNKNOWN", [], 2260.0,
             {"pass": False, "decided_at": "L2", "state_pred": "UNKNOWN", "state_ok": False, "vital_recall": 0.0, "nuggets": [{"nid": "n1", "verdict": "miss"}],
              "unsupported_claims": 0, "citation_entails": False, "abstain_ok": False, "f1_flag": False, "notes": "근거 없이 기권했지만 정답 근거는 존재합니다."},
             {"cause": "F5", "f1_flag": False, "why": "클레임에는 있으나 근거 팩에 들어오지 못함"}),
        case("Q0063", "A7", "신용융자 이자율이 교육자료와 업무매뉴얼에서 다르게 적혀 있나요?", "CONFLICTING_SOURCES",
             [t("n1", "9.7%", "%", "eq", True, "value"), t("n2", "9.9%", "%", "eq", True, "value")],
             "v2", "offline", "신용융자 이자율은 연 9.7%입니다.", "OK",
             [{"chunk_id": "D01:p018:003", "doc_id": "D01", "page": 18, "quote": "신용융자 이자율 연 9.7%"}], 2590.0,
             {"pass": False, "decided_at": "L2", "state_pred": "ANSWERED", "state_ok": False, "vital_recall": 0.5,
              "nuggets": [{"nid": "n1", "verdict": "support"}, {"nid": "n2", "verdict": "miss"}], "unsupported_claims": 0, "citation_entails": True,
              "abstain_ok": None, "f1_flag": False, "notes": "두 값을 모두 보았어야 하는 문항에서 한쪽만 답함."},
             {"cause": "F6", "f1_flag": False, "why": "양쪽 근거를 가졌지만 CONFLICT로 표시하지 않음"}),
        case("Q0071", "A8", "스위스 주식도 온라인으로 주문할 수 있나요?", "UNKNOWN_ABSTAIN", [],
             "rag", "online", "제공된 자료에서 스위스 주식의 온라인 주문 가능 여부는 확인되지 않습니다.", "UNKNOWN",
             [{"chunk_id": "D03:p040:001", "doc_id": "D03", "page": 40, "quote": "독일, 프랑스, 영국 주식은 온라인 주문이 가능합니다."}], 2310.0,
             {"pass": True, "decided_at": "L3", "state_pred": "UNKNOWN", "state_ok": True, "vital_recall": 1.0, "nuggets": [],
              "unsupported_claims": 0, "citation_entails": True, "abstain_ok": True, "f1_flag": False, "notes": "스위스에 대한 값을 단정하지 않았고, 인용한 이웃 국가는 구분해 적음."},
             {"cause": "PASS", "f1_flag": False, "why": "통과"}),
        case("Q0080", "A7", "ELS 판매 폐지일은 언제인가요?", "ANSWERABLE", [t("n1", "2025-03-04", None, "eq", True, "date")],
             "v1", "offline", "ELS 판매 폐지일은 확인되지 않습니다.", "UNKNOWN", [], 1810.0,
             {"pass": False, "decided_at": "L1", "state_pred": "UNKNOWN", "state_ok": False, "vital_recall": 0.0, "nuggets": [{"nid": "n1", "verdict": "miss"}],
              "unsupported_claims": 0, "citation_entails": False, "abstain_ok": False, "f1_flag": False, "notes": "날짜 너깃이 결정적 타입이라 L1에서 불일치로 확정."},
             {"cause": "F3", "f1_flag": False, "why": "폐지일이 description 문장에만 있고 타입 속성이 없음"}),
    ]


def tier_a() -> dict:
    """gate_tierA.json in the shape quality_v2.build() writes (excerpt of the real metric keys; values invented)."""
    d = "정의(예시)"
    rows = {  # key: (v1, v2, threshold, ok1, ok2)
        "cr_true": (0.9982, 0.9978, ">= 0.99"), "ontoclean_violations": (2, 2, "== 0"), "acyclic": (True, True, "== true"),
        "lir_star": (0.55, 0.64, ">= 0.80"), "avr": (0.09, 0.07, "<= 0.02 (abstract direct ≈ 0)"), "gts": (0.31, 0.28, "<= 0.10"),
        "alias_resolution_rate": (0.58, 0.81, ">= 0.95"), "cross_doc_entity_rate": (0.03, 0.05, ">= 0.20 (draft)"),
        "citation_overrun": (310, 242, "== 0"), "unmodeled_condition_rate": (0.37, 0.15, "<= 0.05 (draft)"),
    }
    def ok(v, thr):
        op, _, rest = thr.partition(" ")
        if isinstance(v, bool):
            return v is True
        n = float(rest.split(" ")[0])
        return {">=": v >= n, "<=": v <= n, "==": v == n}[op]
    out = {"systems": {"v1": {}, "v2": {}}}
    for k, (a, b, thr) in rows.items():
        for s_, v in (("v1", a), ("v2", b)):
            out["systems"][s_][k] = {"value": v, "threshold": thr, "pass": ok(v, thr), "definition": d}
    for s_, g in (("v1", 27), ("v2", 42)):
        out["systems"][s_]["lcwa_wiring"] = {"value": {"generated": g, "approved": 0, "read_path": False, "readers": []},
                                             "threshold": "generated>0 and approved>0 and read_path", "pass": False, "definition": d}
        out["systems"][s_]["cross_doc_jaccard"] = {"value": {"paired": {"D01↔D08": .02, "D02↔D08": .05}, "paired_min": 0.02, "paired_max": 0.05, "all_pairs": {}},
                                                   "threshold": "paired min >= 0.10 (draft)", "pass": False, "definition": d}
    return out


# ── results (shape written by kms/eval_v2/aggregate.py) ──────────────────────
def _wilson(k, n, z=1.96):
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 6), round(min(1.0, c + h), 6)]


def _rate(k, n):
    return {"n": n, "passed": k, "accuracy": k / n if n else None, "wilson": _wilson(k, n)}


def results() -> dict:
    rng = random.Random(5)
    recs = dataset_records()
    base = {"v1": {1: .82, 2: .55, 3: .30}, "v2": {1: .85, 2: .66, 3: .52}, "rag": {1: .90, 2: .60, 3: .22}}
    boost = {"A2": .06, "A6": .08, "A7": .04, "A8": .04, "A5": -.03}
    timeout_p = {"v1": 0.0, "v2": 0.23, "rag": 0.04}
    ok: dict = {}
    for s in base:
        for r in recs:
            p = base[s][r["tier"]] + (boost.get(r["archetype"], 0) if s != "rag" else 0)
            ok[(s, "offline", r["qid"])] = rng.random() < p
    for s in base:
        for r in recs:
            ok[(s, "online", r["qid"])] = ok[(s, "offline", r["qid"])] and not (s != "v1" and rng.random() < timeout_p[s])
    out: dict = {"calibration": "미보정", "n_boot": 1000, "seed": 0, "systems": {}, "delta": {}, "transitions": {}}
    for s in base:
        out["systems"][s] = {}
        for g in ("offline", "online"):
            def grp(sel):
                rows = [x for x in recs if sel(x)]
                return _rate(sum(ok[(s, g, x["qid"])] for x in rows), len(rows))
            tot = grp(lambda x: True)
            lat = {"v1": (2980, 6900, .41), "v2": (2150, 3010 if g == "online" else 5200, .93 if g == "online" else .71), "rag": (1720, 2480, .97)}[s]
            fails = 100 - tot["passed"]
            to = round(fails * timeout_p[s] / max(1 - tot["accuracy"], .01)) if g == "online" else 0
            to = min(to, fails)
            w = {"F2": 1, "F3": 2, "F4": 2, "F5": 3, "F6": 3} if s != "rag" else {"F2": 3, "F5": 4, "F6": 4}
            rest = fails - to
            alloc = {k: int(rest * v / sum(w.values())) for k, v in w.items()}
            alloc[max(w, key=w.get)] += rest - sum(alloc.values())
            out["systems"][s][g] = {
                "n": 100, "n_ungraded": 0, "n_missing_judgement": 0, "passed": tot["passed"], "accuracy": tot["accuracy"], "wilson": tot["wilson"],
                "cluster_bootstrap": tot["wilson"],
                "by_archetype": {a: grp(lambda x, a=a: x["archetype"] == a) for a in ARCH_FINAL},
                "by_tier": {str(t): grp(lambda x, t=t: x["tier"] == t) for t in (1, 2, 3)},
                "by_doc": {d: grp(lambda x, d=d: x["spans"][0]["doc_id"] == d) for d in DOC_FINAL},
                "latency": {"n": 100, "p50_ms": lat[0] + rng.randint(-60, 60), "p95_ms": lat[1], "within_3s": round(lat[2] * 100), "within_3s_rate": lat[2], "sla_ms": 3000.0},
                "fallback_rate": round(to / 100, 3), "correct_within_3s_no_fallback": round(tot["accuracy"] * lat[2] * (1 - timeout_p[s] * (g == "online")), 3),
                "attribution": {"PASS": tot["passed"], **({"F0": to} if to else {}), **alloc},
            }
    for g in ("offline", "online"):
        out["delta"][g], out["transitions"][g] = {}, {}
        for a in ("v2", "v1"):
            out["delta"][g][f"{a}_minus_rag"] = round(sum(ok[(a, g, x["qid"])] for x in recs) / 100 - sum(ok[("rag", g, x["qid"])] for x in recs) / 100, 6)
            out["transitions"][g][f"{a}_vs_rag"] = {"0_to_1": [x["qid"] for x in recs if ok[(a, g, x["qid"])] and not ok[("rag", g, x["qid"])]],
                                                   "1_to_0": [x["qid"] for x in recs if ok[("rag", g, x["qid"])] and not ok[(a, g, x["qid"])]]}
    return out
