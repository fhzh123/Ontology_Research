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
    return {
        "g1": {"pass": True, "verifier_a": ["08:00~08:50 거래 가능(필수)", "점검일에는 열리지 않음(필수)"],
               "verifier_b": ["프리마켓 거래시간 08:00부터 08:50", "점검일 제외 조건"], "bijection": "2/2"},
        "g2": {"pass": True, "ablation": [{"sid": "s1", "answer_changes": True}, {"sid": "s2", "answer_changes": True}],
               "lcs_ratio": 0.18, "lcs_limit": 0.25, "rewritten": False, "bm25_top1_solves": False},
        "g3": {"pass": None, "note": "반증 인증서는 A6·A8 문항만 해당합니다."},
        "g4": {"pass": True, "m0": 0, "oracle": 1, "ablations": [{"sid": "s1", "y": 0}, {"sid": "s2", "y": 0}], "sni": 1.0, "tier": 3},
        "g5": {"pass": None, "status": "pending", "in_review_queue": False},
    }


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
    return {
        "corpus_sha256": "9894cd07" + "0" * 56, "dataset_sha256": "b27f31c8" + "0" * 56, "built_at": "2026-12-19T09:00:00+09:00",
        "models": {"generator": "openai:gpt-5.1", "verifier_a": "anthropic:haiku-5.5", "verifier_b": "openai:gpt-4.1-mini",
                   "reader": "anthropic:haiku-5.5"},
        "candidates": 500,
        "gate_survivors": [{"gate": "candidates", "n": 500}, {"gate": "g1", "n": 340}, {"gate": "g2", "n": 233},
                           {"gate": "g3", "n": 188}, {"gate": "g4", "n": 188}, {"gate": "final", "n": 100}],
        "drop_reasons": {"G1 두 검증자의 너깃이 일치하지 않음": 138, "G1 검증 오류": 22, "G2 스팬을 지워도 답이 같음(홉 부족)": 71,
                         "G2 근거 문구를 그대로 옮김": 36, "G3 누수(LEAK)": 17, "G3 너무 쉬운 A8(근접 오답 없음)": 28},
        "review_queue": 15,
    }


# ── eval pipeline ────────────────────────────────────────────────────────────
def eval_cases() -> list[dict]:
    """Seven judged answers across systems/outcomes. Each: question record, run record, judged record, attribution."""
    def case(qid, arch, q, state, nug, system, regime, ans, status, cites, lat, judged, attr, to=False):
        return {"dataset": {"qid": qid, "archetype": arch, "question": q, "expected_state": state, "nuggets": nug},
                "run": {"qid": qid, "system": system, "regime": regime, "answer": ans, "status": status, "citations": cites,
                        "latency_ms": lat, "timeout": to, "error": None},
                "judged": dict({"qid": qid, "system": system, "regime": regime}, **judged), "attr": dict({"qid": qid, "system": system, "regime": regime}, **attr)}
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
    spec = [
        ("CR_true", "어휘 적합률", 0.81, 0.74, "≥ 0.80", "클래스·속성 이름이 코퍼스 어휘에 근거한 비율"),
        ("OntoClean 위반", "rigid가 anti-rigid 아래에 놓인 수", 0, 2, "= 0", "메타속성 위반 건수"),
        ("LIR*", "정의 명시율", 0.92, 0.55, "≥ 0.90", "정의가 적힌 클래스 비율"),
        ("AVR", "abstract 직속 위반율", 0.04, 0.09, "≤ 0.05", "추상 클래스에 직접 붙은 인스턴스 비율"),
        ("루트 도메인 점유율", "한 루트가 차지하는 클래스 비율", 0.38, 0.61, "≤ 0.50", "도메인 쏠림 지표"),
        ("description 덤핑률", "사실이 description에 묻힌 비율", 0.12, 0.31, "≤ 0.20", "타입 속성 대신 설명 문장으로 들어간 클레임"),
        ("별칭 해소율", "같은 대상의 표면형이 합쳐진 비율", 0.77, 0.58, "≥ 0.70", "엔티티 병합 정확도"),
        ("교차 문서 엔티티 비율", "둘 이상 문서에서 만난 엔티티", 0.29, 0.18, "≥ 0.25", "문서 간 연결성"),
        ("LCWA 배선", "생성·승인·읽기 경로 존재", 1.0, 0.33, "= 1.0", "완전성 진술이 읽기 경로까지 이어지는지"),
        ("미모델링 조건 비율", "조건이 문장으로만 남은 클레임", 0.14, 0.37, "≤ 0.20", "condition_text에만 있는 조건"),
    ]
    out: dict = {"systems": {"v1": {}, "v2": {}}}
    for name, definition, v2, v1, thr, longdef in spec:
        for sysname, val in (("v2", v2), ("v1", v1)):
            ok = _check(val, thr)
            out["systems"][sysname][name] = {"value": val, "threshold": thr, "pass": ok, "definition": f"{definition}. {longdef}"}
    return out


def _check(v, thr):
    op, _, num = thr.partition(" ")
    num = float(num)
    return {"≥": v >= num, "≤": v <= num, "=": v == num}[op]


# ── results ─────────────────────────────────────────────────────────────────
def _wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _cell(k, n):
    lo, hi = _wilson(k, n)
    return {"value": round(k / n, 4) if n else 0.0, "lo": round(lo, 4), "hi": round(hi, 4), "n": n, "k": k}


def results() -> dict:
    rng = random.Random(5)
    recs = dataset_records()
    base = {"v1": {1: .82, 2: .55, 3: .30}, "v2": {1: .85, 2: .66, 3: .52}, "rag": {1: .90, 2: .60, 3: .22}}
    boost = {"A2": .06, "A6": .08, "A7": .04, "A8": .04, "A5": -.03}
    hasot = {"v1": 0.0, "v2": 0.23, "rag": 0.04}
    outcome: dict = {}
    for s in base:
        for r in recs:
            p = base[s][r["tier"]] + (boost.get(r["archetype"], 0) if s != "rag" else 0)
            outcome[(s, "offline", r["qid"])] = rng.random() < p
    for s in base:
        for r in recs:
            off = outcome[(s, "offline", r["qid"])]
            outcome[(s, "online", r["qid"])] = off and not (s != "v1" and rng.random() < hasot[s])
    out: dict = {"calibrated": False, "meta": {"n_questions": 100, "dataset_sha256": manifest()["dataset_sha256"]}, "systems": {}, "delta_onto": {}, "transitions": {}}
    for s in base:
        out["systems"][s] = {}
        for g in ("offline", "online"):
            def agg(sel):
                rows = [x for x in recs if sel(x)]
                return _cell(sum(outcome[(s, g, x["qid"])] for x in rows), len(rows))
            blk = {"accuracy": agg(lambda x: True),
                   "by_archetype": {a: agg(lambda x, a=a: x["archetype"] == a) for a in ARCH_FINAL},
                   "by_tier": {str(t): agg(lambda x, t=t: x["tier"] == t) for t in (1, 2, 3)},
                   "by_doc": {d: agg(lambda x, d=d: x["spans"][0]["doc_id"] == d) for d in DOC_FINAL}}
            to = hasot[s] if g == "online" else 0.0
            blk["latency"] = {"p50_ms": {"v1": 2980, "v2": 2150, "rag": 1720}[s] + (rng.randint(-60, 60)), "p95_ms": {"v1": 6900, "v2": 3010 if g == "online" else 5200, "rag": 2480}[s],
                              "within_3s": {"v1": .41, "v2": .93 if g == "online" else .71, "rag": .97}[s]}
            fails = 100 - blk["accuracy"]["k"]
            f0 = round(fails * (to / max(1 - blk["accuracy"]["value"], .01))) if to else 0
            f0 = min(f0, fails)
            rest = fails - f0
            w = {"F2": 1, "F3": 2, "F4": 2, "F5": 3, "F6": 3} if s != "rag" else {"F2": 3, "F5": 4, "F6": 4}
            tot = sum(w.values()); alloc = {k: int(rest * v / tot) for k, v in w.items()}
            alloc[max(w, key=w.get)] += rest - sum(alloc.values())
            blk["attribution"] = {"F0": f0, **alloc}
            blk["fallback_rate"] = round(to, 3)
            blk["clean_3s_rate"] = round(blk["accuracy"]["value"] * (blk["latency"]["within_3s"]) * (1 - to), 3)
            out["systems"][s][g] = blk
    for name, a in (("v2_minus_rag", "v2"), ("v1_minus_rag", "v1")):
        out["delta_onto"][name] = {}
        out["transitions"][name] = {}
        for g in ("offline", "online"):
            d = [outcome[(a, g, x["qid"])] - outcome[("rag", g, x["qid"])] for x in recs]
            m = sum(d) / 100
            se = (sum((x - m) ** 2 for x in d) / 99 / 100) ** .5
            out["delta_onto"][name][g] = {"value": round(m, 4), "lo": round(m - 1.96 * se, 4), "hi": round(m + 1.96 * se, 4)}
            out["transitions"][name][g] = {"0to1": sum(1 for x in d if x > 0), "1to0": sum(1 for x in d if x < 0),
                                           "same_pass": sum(1 for x in recs if outcome[(a, g, x["qid"])] and outcome[("rag", g, x["qid"])]),
                                           "same_fail": sum(1 for x in recs if not outcome[(a, g, x["qid"])] and not outcome[("rag", g, x["qid"])])}
    return out
