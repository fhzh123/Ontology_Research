"""EVAL2 result pages: dataset pipeline, evaluation pipeline, results comparison. Owner: Engineer_1 (t4y).

    python -m kms.eval_v2.report [--out out/eval2] [--docs docs/eval2] [--demo]
    build_all(out_dir="out/eval2", docs_dir="docs/eval2", demo=None) -> list[Path]

Each page is one offline HTML file (no network, no external assets). A page reads its inputs from `out_dir`;
when its primary input is missing it is drawn from fake data and says so in a banner.

Inputs are read exactly as the producers write them (verified against the code, see tests):
  eval_dataset_v2.jsonl, qc_log.jsonl, review_queue.jsonl, dataset_manifest.json   kms/eval_v2/qc.py
  runs/<system>_<regime>.jsonl                                                      kms/eval_v2/systems.py
  judged/<system>_<regime>.jsonl                                                    kms/eval_v2/judge.py
  attribution.jsonl (failures and UNGRADED only; no PASS rows)                      kms/eval_v2/attribute.py
  gate_tierA.json                                                                   kms/eval_v2/quality_v2.py
  results.json (per system and regime: accuracy, wilson, by_*, latency, attribution counts incl. PASS;
                `delta` floats and `transitions` qid lists; no interval on delta)   kms/eval_v2/aggregate.py
  raw_corpus.db (document/chunk only, read-only) for chunk excerpts and per-document chunk counts.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from collections import Counter, defaultdict
from html import escape as _e
from pathlib import Path

from kms.eval_v2 import report_demo as demo
from kms.eval_v2.report_assets import shell

REPORT_DOC = "research_docs/02_ontology_evaluation_dataset_pipeline/Ontology_Evaluation_Dataset_Pipeline_Report.md"
ARCH = {
    "A1": ("단일 타입 값 정밀도", "숫자·단위·시각을 섞지 않고 그대로 옮기는가"),
    "A2": ("분류·부분 상속", "질문엔 하위어, 규칙엔 상위어만 있을 때 이어 붙이는가"),
    "A3": ("다중 조건 결합", "조건 여러 개를 동시에 만족하는 답을 내는가"),
    "A4": ("절차 순서·선행조건", "단계 순서와 선행 조건을 지키는가"),
    "A5": ("완전 열거·집계", "빠뜨리거나 두 번 세지 않고 전부 모으는가"),
    "A6": ("범위 폐쇄 부정", "완전한 목록 밖이라서 ‘아니다’라고 답하는가"),
    "A7": ("교차 문서 충돌·개정", "문서마다 다른 값을 양쪽 다 보여 주는가"),
    "A8": ("근접 오답 UNKNOWN", "비슷해 보이는 값을 지어내지 않고 기권하는가"),
}
GATES = [
    ("g1", "G1", "근거와 결정성", "서로 다른 모델 계열의 검증자 둘이 질문과 근거 스팬만 보고 정답 너깃을 따로 만들고, 둘이 일대일로 맞아야 합니다."),
    ("g2", "G2", "홉 필요성과 지름길 제거", "근거를 하나씩 지우면 답이 바뀌어야 하고, 질문이 근거 문구를 그대로 옮겨서는 안 됩니다."),
    ("g3", "G3", "부재 감사", "범위 밖·UNKNOWN 문항은 BM25 상위 20개 청크에 NEAR_MISS, LEAK, IRRELEVANT 라벨을 붙입니다."),
    ("g4", "G4", "구조 필수성", "청크 RAG만으로 풀리는지 재서 Tier를 매깁니다. 풀린다고 버리지 않고 Tier 1로 내립니다."),
    ("g5", "G5", "사람 점검", "검증자끼리 어긋났거나 경계에 있는 문항이 사람에게 갑니다."),
]
FUNNEL = {"candidates": "후보", "g1": "G1 통과", "g2": "G2 통과", "g3": "G3 통과", "g4": "G4 통과(Tier 부여)", "final": "출고"}
SYS_DESC = {
    "v1": "금융 시드 온톨로지와 3단계 순차 라우터(사실, SQL, 검색).",
    "v2": "도메인 중립 온톨로지와 근거를 한 번에 모으는 LLM 1회 라우터.",
    "rag": "온톨로지 없이 청크 검색만 쓰는 기준선.",
}
LAYERS = ["L1", "L2", "L3"]
FSTAGES = [
    ("F0", "SLA 타임아웃", "제한 시간 안에 답이 만들어지지 않았다", True),
    ("F2", "수집", "정답 근거 청크가 근거 후보에 들어오지 못했다", True),
    ("F3", "TBox 공백", "청크에는 있지만 타입 속성이 없어 버려지거나 description에 묻혔다", False),
    ("F4", "ABox 추출", "속성은 있으나 추출이 놓쳤거나 엔티티가 갈라졌다", False),
    ("F5", "검색", "클레임이나 청크에 있으나 근거 팩에 못 들어왔다", True),
    ("F6", "추론", "근거를 보고도 틀렸거나 충돌을 표시하지 않았다", True),
]
REGIMES = {"offline": "Offline", "online": "Online"}
ORDER = ["v1", "v2", "rag"]


# ── loading ──────────────────────────────────────────────────────────────────
def _jl(p: Path) -> list[dict] | None:
    if not p.exists():
        return None
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _js(p: Path):
    if not p.exists():
        return None
    obj = json.loads(p.read_text(encoding="utf-8"))
    return obj[0] if isinstance(obj, list) and len(obj) == 1 else obj


def _by_system(d: Path) -> dict[tuple[str, str], list[dict]]:
    """Group by the system/regime written inside the records (as aggregate.py does); fall back to the file name."""
    out = {}
    if d.is_dir():
        for f in sorted(d.glob("*.jsonl")):
            rows = _jl(f) or []
            if rows and rows[0].get("system") and rows[0].get("regime"):
                out[(rows[0]["system"], rows[0]["regime"])] = rows
                continue
            s, _, r = f.stem.rpartition("_")
            if s and r in REGIMES:
                out[(s, r)] = rows
    return out


def load(out_dir: Path) -> dict:
    o = Path(out_dir)
    return {"dir": o, "dataset": _jl(o / "eval_dataset_v2.jsonl"), "manifest": _js(o / "dataset_manifest.json"),
            "qc_log": _jl(o / "qc_log.jsonl"), "review": _jl(o / "review_queue.jsonl"), "candidates": _jl(o / "candidates.jsonl"),
            "runs": _by_system(o / "runs"), "judged": _by_system(o / "judged"), "attribution": _jl(o / "attribution.jsonl"),
            "tier_a": _js(o / "gate_tierA.json"), "results": _js(o / "results.json")}


def _chunk_text(out_dir: Path, chunk_id: str) -> str | None:
    p = Path(out_dir) / "raw_corpus.db"
    if not p.exists():
        return None
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        r = c.execute("SELECT text FROM chunk WHERE chunk_id=?", (chunk_id,)).fetchone()
    finally:
        c.close()
    return r[0] if r else None


def _chunk_counts(out_dir: Path) -> dict[str, int] | None:
    p = Path(out_dir) / "raw_corpus.db"
    if not p.exists():
        return None
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        return dict(c.execute("SELECT doc_id, count(*) FROM chunk GROUP BY 1").fetchall())
    finally:
        c.close()


# ── small helpers ────────────────────────────────────────────────────────────
def e(x) -> str:
    return _e("" if x is None else str(x), quote=True)


def pct(v, d=0) -> str:
    return "—" if v is None else f"{v * 100:.{d}f}%"


def pts(v, d=1) -> str:
    return "—" if v is None else f"{v * 100:+.{d}f}점"


def ms(v) -> str:
    return "—" if v is None else (f"{v / 1000:.2f}초" if v >= 1000 else f"{v:.0f}ms")


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return max(0.0, c - h), min(1.0, c + h)


def cell(x) -> dict | None:
    """Normalise a results cell. Accepts aggregate.py blocks ({accuracy, wilson:[lo,hi], n}), {value, lo, hi, n}, or a float."""
    if x is None:
        return None
    if not isinstance(x, dict):
        return {"value": float(x), "lo": None, "hi": None, "n": None}
    v = x.get("accuracy", x.get("value"))
    n = x.get("n")
    lo, hi = x.get("lo"), x.get("hi")
    w = x.get("wilson")
    if w and len(w) == 2:
        lo, hi = w
    if lo is None and v is not None and n:
        lo, hi = wilson(round(v * n), n)
    return {"value": v, "lo": lo, "hi": hi, "n": n}


def meter(c: dict) -> str:
    v, lo, hi = c["value"], c["lo"], c["hi"]
    band = f'<i style="left:{lo * 100:.1f}%;width:{max(hi - lo, 0) * 100:.1f}%"></i>' if lo is not None else ""
    return f'<div class="meter" aria-hidden="true">{band}<u style="left:{v * 100:.1f}%"></u></div>'


def acc_html(x, ref=None, extra: str = "") -> str:
    c = cell(x)
    if c is None or c["value"] is None:
        return '<span class="muted">—</span>'
    rng = f"{c['lo'] * 100:.0f} ~ {c['hi'] * 100:.0f}" if c["lo"] is not None else ""
    n = f"n={c['n']}" if c["n"] else ""
    sub = ", ".join(t for t in (rng, n) if t)
    d = ""
    r = cell(ref)
    if r and r["value"] is not None and ref is not x:
        diff = c["value"] - r["value"]
        sep = c["lo"] is not None and r["lo"] is not None and (c["lo"] > r["hi"] or c["hi"] < r["lo"])
        if sep:
            d = f'<small class="{"pos" if diff > 0 else "neg"}">rag보다 {abs(diff) * 100:.0f}%p {"높음" if diff > 0 else "낮음"}</small>'
    more = "".join(f"<br>{t}" for t in (extra, d) if t)
    return (f'<div class="acc" role="group" aria-label="정확도 {pct(c["value"])}"><b>{pct(c["value"])}</b>{meter(c)}'
            f'<small>{e(sub)}</small>{more}</div>')


def sys_order(names) -> list[str]:
    names = list(dict.fromkeys(names))
    return [s for s in ORDER if s in names] + sorted(s for s in names if s not in ORDER)


def chip(text, kind="") -> str:
    return f'<span class="chip {kind}">{e(text)}</span>'


def foot_html(demo_mode: bool, extra: str = "") -> str:
    return (f"<p>근거 문서: <code>{e(REPORT_DOC)}</code></p>{extra}"
            f"<p>생성 {time.strftime('%Y-%m-%d %H:%M')}{'. 예시 데이터' if demo_mode else ''}</p>")


_BR = re.compile(r"<br\s*/?>", re.I)
_SEP = re.compile(r"^\s*\|[\s:\-|]+\|\s*$")


def prettify(text: str) -> tuple[str, list[int]]:
    """Display-only rendering of a chunk: <br> becomes a line break, markdown table rows become ' │ ' separated cells,
    separator rows (|---|---|) disappear. Returns (display text, m) where m[i] is the display offset of source offset i
    (len(text)+1 entries), so span offsets of the untouched source keep working."""
    out: list[str] = []
    n = 0
    m = [0] * (len(text) + 1)

    def put(x: str) -> None:
        nonlocal n
        out.append(x)
        n += len(x)

    pos = 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        table = body.lstrip().startswith("|")
        if table and _SEP.match(body):
            for k in range(len(line)):
                m[pos + k] = n
            pos += len(line)
            continue
        lead = len(body) - len(body.lstrip())
        i = 0
        while i < len(body):
            m[pos + i] = n
            br = _BR.match(body, i)
            if br:
                for k in range(i, br.end()):
                    m[pos + k] = n
                put("\n")
                i = br.end()
            elif table and body[i] == "|":
                if not (i == lead or body[i + 1:].strip() == ""):
                    put(" │ ")
                i += 1
            else:
                put(body[i])
                i += 1
        for k in range(len(line) - len(body)):
            m[pos + len(body) + k] = n
        put(line[len(body):])
        pos += len(line)
    m[len(text)] = n
    return "".join(out), m


def highlight(text: str, spans: list[dict], pad: int = 140) -> str:
    """Escape the chunk with <mark> around spans ({start,end,sid,text} in SOURCE offsets); long chunks are windowed
    around the marks. Markdown pipes and <br> are interpreted for display only."""
    disp, m = prettify(text)
    marks = []
    for s in spans:
        a, b = s["start"], s["end"]
        if text[a:b] != s.get("text", text[a:b]):
            i = text.find(s["text"])
            if i < 0:
                continue
            a, b = i, i + len(s["text"])
        marks.append((m[a], m[b], s["sid"]))
    marks.sort()
    lo = max(0, min((x[0] for x in marks), default=0) - pad)
    hi = min(len(disp), max((x[1] for x in marks), default=len(disp)) + pad)
    out, cur = [], lo
    for a, b, sid in marks:
        if a < cur:
            continue
        out += [e(disp[cur:a]), f'<mark data-s="{e(sid)}">{e(disp[a:b])}</mark>']
        cur = b
    out.append(e(disp[cur:hi]))
    return ("…" if lo > 0 else "") + "".join(out) + ("…" if hi < len(disp) else "")


def tabs(group: str, items: list[tuple[str, str, str, str, str]], label: str = "") -> str:
    """items: (pane id, node text, title, sub, state) → rail of tab buttons driving panes with data-pane-of=group."""
    lis = []
    for i, (pid, node, title, sub, state) in enumerate(items):
        sel = "true" if i == 0 else "false"
        lis.append(f'<li role="presentation"><button role="tab" type="button" id="tab-{e(pid)}" data-for="{e(pid)}" aria-selected="{sel}" aria-controls="{e(pid)}">'
                   f'<span class="node {state}">{e(node)}</span><span><span class="t">{e(title)}</span><span class="d">{e(sub)}</span></span></button></li>')
    return (f'<ol class="rail" role="tablist" aria-label="{e(label)}" aria-orientation="vertical" data-tabs data-panes="{e(group)}">{"".join(lis)}</ol>')


# ── page 1: dataset pipeline ─────────────────────────────────────────────────
REASONS = [("G1 mismatch", "G1 두 검증자의 답이 정답 너깃과 일치하지 않음"), ("LEAK", "G3 누수: 근접 오답 청크가 실제 답을 줌"),
           ("invalid closure", "G3 폐쇄 근거가 불충분함(A6)"), ("no upper-quartile near miss", "G3 너무 쉬운 기권 문항(근접 오답 없음)"),
           ("schema:", "스키마 검사 실패"), ("error:", "처리 오류")]


def _drop_reasons(qc_log: list[dict] | None) -> dict[str, int]:
    out: Counter = Counter()
    for r in qc_log or []:
        why = r.get("reason")
        if not why:
            if r.get("selected") is False:
                out["품질 검사는 통과했지만 문서·유형 쿼터 밖이라 뽑히지 않음"] += 1
            continue
        out[next((t for k, t in REASONS if why.startswith(k)), why)] += 1
    return dict(out)


def _atom_text(a: dict) -> str:
    s = str(a.get("value"))
    if a.get("unit"):
        s += f" {a['unit']}"
    tags = [t for t in ({"eq": "", "ge": "이상", "le": "이하", "range": "구간"}.get(a.get("comparator") or "", a.get("comparator")),
                        "부정" if a.get("polarity") == "neg" else "") if t]
    return s + (f" ({', '.join(tags)})" if tags else "")


def _gate_state(rec: dict, qc: dict, g: str) -> str:
    if g == "g5":
        return "wait"
    if g == "g3" and rec.get("archetype") not in ("A6", "A8"):
        return "off"
    v = qc.get(g) if qc else (rec.get("qc") or {}).get(g)
    return "ok" if v is True else "bad" if v is False else "off"


def _gate_sub(g: str, st: str, qc: dict, rec: dict) -> str:
    if g == "g5":
        return "사람 확인 대기"
    if g == "g3" and st == "off":
        return "해당 없음(A6·A8 전용)"
    if g == "g2" and st == "ok":
        return "진단만 하고 탈락시키지 않음"
    if g == "g4" and st == "ok":
        return f"Tier {rec.get('tier', qc.get('tier', '—'))} 부여"
    return {"ok": "통과", "bad": "탈락", "off": "기록 없음"}[st]


def _pane_g1(q: dict, arch: str) -> str:
    if not q:
        return '<p class="muted">이 문항의 G1 기록이 qc_log에 없습니다.</p>'
    if q.get("g1_deferred"):
        return '<p>기권(A8) 문항은 근거 스팬이 없어 G1에서 따로 도출할 값이 없습니다. 검사는 G3의 반증 인증서로 넘어갑니다.</p>'
    ders, rt = q.get("derivations") or [], q.get("roundtrip") or []
    cols = ""
    for i, name in enumerate(("검증자 A", "검증자 B")):
        dv = ders[i] if i < len(ders) else None
        li = "".join(f"<li>{e(_atom_text(a))}</li>" for a in (dv or {}).get("nuggets", [])) or '<li class="muted">값 없음</li>'
        ok = rt[i] if i < len(rt) else None
        cols += (f'<div><p class="mini">{name}</p><p style="margin:0 0 .3rem">{e((dv or {}).get("state", "—"))} '
                 f'{chip("정답과 일치", "ok") if ok else chip("정답과 불일치", "bad") if ok is False else ""}</p><ul class="plain">{li}</ul></div>')
    allok = bool(rt) and all(rt)
    return (f'<p>두 검증자는 정답을 보지 못한 채 질문과 근거 스팬만으로 답을 도출했습니다. '
            f'<span class="verdict {"ok" if allok else "bad"}">{"둘 다 정답 너깃과 일치했습니다" if allok else "일치하지 않아 탈락했습니다"}</span>.</p>'
            f'<div class="versus">{cols}</div>')


def _pane_g2(q: dict) -> str:
    if not q:
        return '<p class="muted">이 문항의 G2 기록이 qc_log에 없습니다.</p>'
    rows = "".join(f"<tr><td>{e(sid)}</td><td>{chip('지워도 답이 나옴', 'bad') if solved else chip('지우면 답이 안 나옴', 'ok')}</td></tr>"
                   for sid, solved in (q.get("ablation") or {}).items())
    t = ('<p>근거를 하나씩 지우고 리더가 여전히 답을 맞히는지 봤습니다. 지워도 풀리는 근거는 홉 수가 틀렸다는 뜻입니다. '
         '이 관문은 기록만 하고 문항을 버리지 않습니다.</p>')
    if rows:
        t += f'<div class="tablewrap"><table><thead><tr><th>지운 스팬</th><th>결과</th></tr></thead><tbody>{rows}</tbody></table></div>'
    lb, la = q.get("lcs_before"), q.get("lcs_after")
    if la is not None:
        t += f'<p style="margin-top:.8rem">질문과 근거의 최장 공통 부분문자열 비율은 {la:.2f}로 한도 0.25를 {"넘지 않았습니다" if la <= .25 else "넘었습니다"}.'
        if q.get("original_question"):
            t += f' 원래 질문은 {lb:.2f}여서 한 번 다시 썼습니다.'
        t += "</p>"
    if "top1" in q:
        t += f'<p>BM25 1위 청크만으로 {"풀립니다. Tier 1로 내려갑니다." if q["top1"] else "풀리지 않습니다."}</p>'
    return t


def _pane_g3(q: dict, rec: dict) -> str:
    if rec.get("archetype") not in ("A6", "A8"):
        return '<p class="muted">반증 인증서는 범위 폐쇄(A6)와 근접 오답 UNKNOWN(A8) 문항에만 붙습니다. 이 문항은 해당하지 않습니다.</p>'
    cert = rec.get("neg_certificate") or []
    cnt = Counter(c.get("label") for c in cert)
    chips = "".join(chip(f"{k} {v}", {"NEAR_MISS": "wait", "LEAK": "bad"}.get(k, "")) for k, v in cnt.items())
    au = (q or {}).get("audits") or []
    closed = "".join(f"<li>검증자 {'AB'[i]}: 완전 목록 밖이라고 {'판단' if a.get('closed_and_outside') else '판단하지 않음'}</li>" for i, a in enumerate(au)) if rec.get("archetype") == "A6" else ""
    top = "".join(f"<tr><td class='n'>{e(c.get('rank'))}</td><td>{e(c.get('chunk_id'))}</td><td>{e(c.get('label'))}</td></tr>" for c in sorted(cert, key=lambda c: c.get("rank", 99))[:8])
    return (f'<p>BM25 상위 {len(cert)}개 청크에 두 검증자가 라벨을 붙였습니다. {chips}'
            f'{" 두 검증자의 라벨이 엇갈린 항목이 있습니다." if (q or {}).get("label_disagreement") else ""}</p>'
            + (f'<ul class="plain">{closed}</ul>' if closed else "")
            + (f'<div class="tablewrap"><table><thead><tr><th class="n">순위</th><th>청크</th><th>라벨</th></tr></thead><tbody>{top}</tbody></table></div>' if top else ""))


def _pane_g4(q: dict, rec: dict) -> str:
    if not q:
        return '<p class="muted">이 문항의 G4 기록이 qc_log에 없습니다.</p>'
    yn = lambda v: chip("정답" if v else "오답", "ok" if v else "bad")
    ab = "".join(f"<li>{e(sid)}를 뺀 경우: {yn(v)}</li>" for sid, v in (q.get("ablation") or {}).items())
    return (f'<p>고정된 리더 하나로 조건을 바꿔 돌렸습니다.</p><ul class="plain">'
            f'<li>청크 RAG 상위 5개만: {yn(q.get("m0"))}</li><li>정답 근거만 준 경우: {yn(q.get("oracle"))}</li>{ab}</ul>'
            f'<p style="margin-top:.8rem">구조 필수성 지수는 {q.get("sni", "—")}, 배정된 층은 <b>Tier {e(q.get("tier", rec.get("tier", "—")))}</b>입니다. '
            f'청크 RAG가 맞히면 Tier 1로 내릴 뿐 버리지 않습니다.</p>')


def _pane_g5(queued: bool) -> str:
    where = "검토 큐에 들어 있습니다." if queued else "검토 큐 밖입니다."
    return (f'<p>이 문항은 {where} 어느 쪽이든 <b>사람이 확인하기 전 상태(pending)</b>입니다. '
            f'사람 검증이 끝난 것처럼 읽히지 않도록, 이 보고서는 G5를 통과로 세지 않습니다.</p>')


def _pick_specimen(d: dict, qcs: dict) -> tuple[dict, dict, dict]:
    best = None
    for r in d["dataset"]:
        q = qcs.get(r["qid"])
        score = (len({s.get("chunk_id") for s in r.get("spans", [])}) > 1) * 2 + (r.get("archetype") in ("A3", "A4", "A7")) + bool(q) + bool(q and q.get("g1") is True)
        if best is None or score > best[0]:
            best = (score, r)
    rec = best[1]
    chunks = {}
    for s in rec.get("spans", []):
        t = _chunk_text(d["dir"], s["chunk_id"])
        if t:
            chunks[s["chunk_id"]] = t
    return rec, qcs.get(rec["qid"], {}), chunks


def dataset_page(d: dict, force_demo: bool = False) -> str:
    is_demo = force_demo or not d["dataset"]
    if is_demo:
        dataset, man, qc_log = demo.dataset_records(), demo.manifest(), demo.qc_rows()
        rec = demo.specimen()
        chunks, counts = rec["_chunks"], demo.DOC_CHUNKS
        queued_ids = {"Q0003"}
    else:
        dataset, man, qc_log = d["dataset"], d["manifest"] or {}, d["qc_log"] or []
        qcs = {r["qid"]: r for r in qc_log}
        rec, _qc, chunks = _pick_specimen(d, qcs)
        counts = _chunk_counts(d["dir"])
        queued_ids = {r["qid"] for r in d["review"] or []}
    qcs = {r["qid"]: r for r in qc_log}
    qc = qcs.get(rec["qid"], {})
    spans = rec.get("spans", [])
    n_final = len(dataset)
    review_n = man.get("review_pending", len(queued_ids))
    n_cand = man.get("candidates") or (len(d["candidates"]) if d.get("candidates") else None)
    lead = (f"원문 청크만 보고 만든 후보 {n_cand}개 중 {n_final}문항이 남기까지, 한 문항이 실제로 무엇을 검사받았는지 따라갑니다."
            if n_cand else f"원문 청크만 보고 만든 문항 {n_final}개가 어떤 관문을 지나 남았는지, 한 문항을 따라갑니다.")

    blocks = []
    for cid in dict.fromkeys(s["chunk_id"] for s in spans if s.get("chunk_id")):
        ss = [dict(s) for s in spans if s.get("chunk_id") == cid]
        txt = chunks.get(cid)
        body = highlight(txt, ss) if txt else "".join(f'<mark data-s="{e(s["sid"])}">{e(s.get("text", ""))}</mark> ' for s in ss)
        meta = f'{e(ss[0]["doc_id"])} {ss[0]["page"]}쪽, 청크 {e(cid)}' + ("" if txt else " (원문 청크를 찾지 못해 근거 문구만 보입니다)")
        legend = " ".join(f'<mark data-s="{e(s["sid"])}">{e(s["sid"])}</mark>' for s in ss)
        blocks.append(f'<div class="sheet" style="margin-bottom:1rem"><pre class="src">{body}</pre><div class="cap">{meta}. 근거 {legend}</div></div>')
    if len(blocks) > 1:
        blocks = [blocks[0], f'<details class="more src-more"><summary>이어지는 원문 {len(blocks) - 1}개 더 보기</summary>{"".join(blocks[1:])}</details>']
    if not blocks:
        blocks.append('<div class="note"><h3>근거 스팬이 없는 문항입니다</h3><p>기권(A8) 문항은 정답 근거가 없고, 대신 G3의 반증 인증서가 붙습니다.</p></div>')
    nug = "".join(
        f'<li>{chip("필수", "ok") if n.get("vital") else chip("선택")} {e(n.get("value"))}{" " + e(n["unit"]) if n.get("unit") else ""}'
        f'{" (부정)" if n.get("polarity") == "neg" else ""} <span class="muted">{e(n.get("kind"))}, 근거 {e(", ".join(n.get("span_ids", [])))}</span></li>'
        for n in rec.get("nuggets", [])) or '<li class="muted">정답 너깃 없음. 기권이 정답입니다.</li>'
    a_name, a_desc = ARCH.get(rec.get("archetype"), ("", ""))
    sc = rec.get("scope") or {}
    record = (f'<h2 class="sr">문항 {e(rec["qid"])}</h2><p class="q">{e(rec["question"])}</p><dl class="kv">'
              f'<dt>문항 유형</dt><dd>{e(rec.get("archetype"))} {e(a_name)}</dd>'
              f'<dt>기대 상태</dt><dd>{e(rec.get("expected_state"))}</dd>'
              + (f'<dt>조건</dt><dd>{e(", ".join(sc.get("conditions", [])))}</dd>' if sc.get("conditions") else "")
              + (f'<dt>모범 답</dt><dd>{e(rec["reference_answer"])}</dd>' if rec.get("reference_answer") else "")
              + f'<dt>정답 너깃</dt><dd><ul class="plain">{nug}</ul></dd>'
              + (f'<dt>증명 조합</dt><dd>{e(" + ".join(rec["proof_groups"][0]))}</dd>' if rec.get("proof_groups") else "")
              + f'<dt>문항 번호</dt><dd>{e(rec["qid"])}</dd></dl>')

    items, panes = [], []
    for g, nm, title, rule in GATES:
        st = _gate_state(rec, qc, g)
        pid = f"gate-{g}"
        items.append((pid, nm, title, _gate_sub(g, st, qc, rec), st))
        inner = {"g1": lambda: _pane_g1(qc, rec.get("archetype")), "g2": lambda: _pane_g2(qc), "g3": lambda: _pane_g3(qc, rec),
                 "g4": lambda: _pane_g4(qc, rec), "g5": lambda: _pane_g5(rec["qid"] in queued_ids)}[g]()
        panes.append(f'<div class="pane sheet" id="{pid}" role="tabpanel" aria-labelledby="tab-{pid}" data-pane-of="gates"><h3>{nm} {e(title)}</h3><p class="muted">{e(rule)}</p>{inner}</div>')
    stepper = f'<div class="stepper">{tabs("gates", items, "문항이 지나는 관문")}<div>{"".join(panes)}</div></div>'

    # funnel: counts straight from dataset_manifest.json
    gates = man.get("gates") or {}
    surv = [(k, lab, man[k]) for k, lab in (("candidates", "후보"), ("schema_valid", "형식 검사 통과")) if man.get(k) is not None]
    surv += [(g, lab, gates[g]) for g, lab in (("g1", "G1 통과"), ("g2", "G2 진단 완료"), ("g3", "G3 통과"), ("g4", "G4 완료(Tier 부여)")) if g in gates]
    surv.append(("final", "출고", man.get("selected", n_final)))
    mx = max((n for _, _, n in surv), default=1) or 1
    frows = "".join(f'<div class="row"><span class="lab">{e(lab)}</span>'
                    f'<div class="track"><div class="fill{" blue" if k == "final" else ""}" style="width:{n / mx * 100:.1f}%"></div></div>'
                    f'<span class="val">{n}</span></div>' for k, lab, n in surv)
    drops = _drop_reasons(qc_log)
    drop_html = ""
    if drops:
        dr = "".join(f'<tr><td>{e(k)}</td><td class="n">{v}</td></tr>' for k, v in sorted(drops.items(), key=lambda kv: -kv[1]))
        drop_html = f'<div class="tablewrap"><table><thead><tr><th>남지 못한 이유</th><th class="n">문항 수</th></tr></thead><tbody>{dr}</tbody></table></div>'
    funnel = f'<div class="two even"><div class="rows">{frows}</div><div>{drop_html or "<p class=muted>qc_log.jsonl이 없어 탈락 사유를 집계하지 못했습니다.</p>"}</div></div>'

    ac = Counter(r["archetype"] for r in dataset)
    at = man.get("archetype_targets") or {}
    arows = "".join(f'<tr><td>{e(a)} {e(ARCH[a][0])}</td><td class="muted">{e(ARCH[a][1])}</td><td class="n">{ac.get(a, 0)}</td>'
                    + (f'<td class="n">{at[a]}</td>' if at else "") + "</tr>" for a in ARCH)
    dc = Counter((r.get("spans") or [{}])[0].get("doc_id", "기권") for r in dataset)
    drows = ""
    for doc in sorted(set(dc) | set(counts or {})):
        share = dc.get(doc, 0) / max(n_final, 1)
        ch = f'<td class="n">{counts.get(doc, "—")}</td>' if counts else ""
        drows += (f'<tr><td>{e(doc)}</td>{ch}<td class="n">{dc.get(doc, 0)}</td><td style="min-width:7rem"><div class="track"><div class="fill" style="width:{min(share / .3, 1) * 100:.1f}%"></div>'
                  f'<span class="mark20" style="left:{.2 / .3 * 100:.1f}%"></span></div></td></tr>')
    tc = Counter(str(r.get("tier")) for r in dataset)
    tt = {str(k): v for k, v in (man.get("tier_targets") or {"1": 11, "2": 33, "3": 56}).items()}
    trows = "".join(f'<tr><td>Tier {t}</td><td class="n">{tc.get(t, 0)}</td><td class="n">{tt.get(t, "—")}</td></tr>' for t in ("1", "2", "3"))
    comp = (f'<div class="comp"><div><h3>문항 유형</h3><div class="tablewrap"><table><thead><tr><th>유형</th><th>검사하는 것</th><th class="n">문항</th>{"<th class=n>목표</th>" if at else ""}</tr></thead><tbody>{arows}</tbody></table></div></div>'
            f'<div class="stackcol"><div><h3>문서별 몫</h3><div class="tablewrap"><table><thead><tr><th>문서</th>{"<th class=n>청크</th>" if counts else ""}<th class="n">문항</th><th>20% 한도</th></tr></thead><tbody>{drows}</tbody></table></div>'
            f'<p class="sub" style="margin-top:.5rem">점선이 문서 하나가 가질 수 있는 몫의 한도 20%입니다.</p></div>'
            f'<div><h3>Tier 배분</h3><div class="tablewrap"><table><thead><tr><th>층</th><th class="n">문항</th><th class="n">목표</th></tr></thead><tbody>{trows}</tbody></table></div>'
            f'<p class="sub" style="margin-top:.5rem">Tier 3은 Tier 배정용 고정 검증 조건(BM25 상위 5개 청크와 Haiku 리더)에서 풀리지 않은 문항입니다.</p></div></div></div>')

    models = man.get("models") or {}
    mrows = "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in models.items())
    gaps = []
    if man.get("shortfall"):
        gaps.append(f"목표 {man.get('target')}문항에 {man['shortfall']}문항이 모자랍니다.")
    if man.get("below_minimum"):
        gaps.append(f"문서 {', '.join(map(str, man['below_minimum']))}는 최소 3문항을 채우지 못했습니다.")
    gap_html = f'<div class="note warn"><h3>쿼터를 채우지 못한 곳</h3><p>{e(" ".join(gaps))}</p></div>' if gaps else ""
    notes = (f'<div class="two even"><div><div class="note warn"><h3>사람이 아직 보지 않았습니다</h3>'
             f'<p>G5는 {review_n}문항이 검토 큐에 올라가 있고 모두 <b>pending</b>입니다. 이 {n_final}문항은 사람 검증을 거치지 않았습니다.</p></div>'
             f'{("<div style=margin-top:1rem></div>" + gap_html) if gap_html else ""}</div>'
             f'<div class="note"><h3>출제자는 온톨로지를 보지 못했습니다</h3><p>문항은 문서와 청크 사본에서만 만들었고, 클래스·클레임·충돌 테이블은 읽기 단계에서 막혀 있습니다. '
             f'출제 모델과 검증 모델의 계열도 나눴습니다.</p>'
             + (f'<div class="tablewrap"><table><tbody>{mrows}</tbody></table></div>' if mrows else "") + '</div></div>')

    body = (
        f'<div class="wrap"><header class="top"><h1>문항 하나가 다섯 관문을 지나는 과정</h1><p class="lead">{e(lead)}</p></header>'
        f'<section class="first"><div class="two qfirst"><div>{"".join(blocks)}</div><div class="sheet pad">{record}</div></div></section>'
        f'<section><h2>관문마다 이 문항에 일어난 일</h2><p class="sub">왼쪽 관문을 고르면 기록이 바뀝니다. 색은 통과(파랑), 탈락(빨강), 사람 확인 대기(노랑)입니다.</p>{stepper}</section>'
        f'<section><h2>후보가 출고 문항이 되기까지</h2><p class="sub">풀 수 있다는 이유로 문항을 버리지 않습니다. 청크 RAG가 맞히면 Tier 1로 내릴 뿐이고, 버리는 경우는 G1 실패, 오류, 누수, 너무 쉬운 기권 문항입니다.</p>{funnel}</section>'
        f'<section><h2>출고된 문항의 구성</h2>{comp}</section>'
        f'<section><h2>이 데이터셋을 읽을 때</h2>{notes}</section></div>')
    extra = f"<p>데이터셋 해시 {e(str(man.get('dataset_sha256', '—'))[:16])}, 코퍼스 해시 {e(str(man.get('corpus_sha256', '—'))[:16])}.</p>" if man else ""
    return shell(title="데이터셋 구성 | 평가 데이터셋 v2", current="dataset_pipeline.html", body=body, demo=is_demo, foot=foot_html(is_demo, extra))


# ── page 2: evaluation pipeline ──────────────────────────────────────────────
def _why(a: dict | None, j: dict) -> str:
    det = (a or {}).get("detail") or {}
    if det.get("why"):
        return det["why"]
    if det.get("nuggets"):
        return "; ".join(f'{n["nid"]} {n["stage"]}: {n["why"]}' for n in det["nuggets"])
    return det.get("notes") or j.get("notes", "")


def _cases(d: dict) -> list[dict]:
    ds = {r["qid"]: r for r in d["dataset"] or []}
    runs = {(s, r, x["qid"]): x for (s, r), xs in d["runs"].items() for x in xs}
    attr = {(a["system"], a["regime"], a["qid"]): a for a in d["attribution"] or []}
    cands = []
    for (s, r), xs in sorted(d["judged"].items(), key=lambda kv: (sys_order([kv[0][0]])[0] != "v2", kv[0])):
        for j in xs:
            q = ds.get(j["qid"])
            if not q:
                continue
            a = attr.get((s, r, j["qid"]))
            cause = "PASS" if j.get("pass") is True else "UNGRADED" if j.get("pass") is None else (a or {}).get("cause", "미귀속")
            cands.append({"dataset": q, "run": runs.get((s, r, j["qid"]), {}), "judged": j, "attr": a, "cause": cause})
    picked, seen = [], set()
    for c in cands:
        key = (c["cause"], c["judged"].get("decided_at") if c["cause"] == "PASS" else None)
        if key not in seen and len(picked) < 7:
            seen.add(key)
            picked.append(c)
    return picked


def _quote(text, limit: int = 140) -> str:
    """A cited quote for display: <br> and markdown pipes interpreted, long ones folded behind a summary."""
    disp = prettify(str(text or ""))[0].strip()
    if len(disp) <= limit:
        return f'<span class="quote">{e(disp)}</span>'
    return f'<details class="more"><summary>{e(disp[:limit].replace(chr(10), " "))}…</summary><span class="quote">{e(disp)}</span></details>'


def _det(n: dict) -> bool:
    return n.get("kind") in ("value", "time", "date", "state", "count")


def _case_html(i: int, c: dict) -> str:
    q, r, j, a = c["dataset"], c["run"], c["judged"], c.get("attr")
    cause = c.get("cause") or ("PASS" if j.get("pass") is True else "UNGRADED" if j.get("pass") is None else (a or {}).get("cause", "미귀속"))
    ran = LAYERS.index(j["decided_at"]) + 1 if j.get("decided_at") in LAYERS else 3
    verd = {n["nid"]: n["verdict"] for n in j.get("nuggets", [])}
    vk = {"support": "ok", "partial": "wait", "miss": "bad", "contradict": "bad"}
    vt = {"support": "일치", "partial": "일부만", "miss": "빠짐", "contradict": "모순"}
    nug = q.get("nuggets", [])
    nl = "".join(f'<li>{chip("필수", "ok") if n.get("vital") else chip("선택")} {e(n.get("value"))}{" " + e(n["unit"]) if n.get("unit") else ""}'
                 f' <span class="muted">{e(n.get("kind"))}</span></li>' for n in nug) or '<li class="muted">정답 너깃 없음. 값을 단정하지 않으면 통과합니다.</li>'
    cites = "".join(f'<li class="muted">{e(x.get("doc_id"))} {e(x.get("page"))}쪽: {_quote(x.get("quote"))}</li>' for x in r.get("citations", [])) or '<li class="muted">인용 없음</li>'
    ok = j.get("pass")
    kind = "ok" if ok else "wait" if ok is None else "bad"
    sysname = r.get("system", j["system"])
    head = (f'<p class="q">{e(q["question"])}</p><p>{chip(q.get("archetype"))}{chip(q.get("expected_state"))}{chip(sysname + " / " + REGIMES.get(j["regime"], j["regime"]))}'
            f'{chip("응답 " + str(r.get("status", "—")))}{chip(ms(r.get("latency_ms")))}{chip("타임아웃", "bad") if r.get("timeout") else ""}</p>')
    versus = (f'<div class="versus"><div><p class="mini">정답 너깃</p><ul class="plain">{nl}</ul></div>'
              f'<div><p class="mini">시스템 응답</p><p style="margin:0 0 .4rem">{e(r.get("answer", "—"))}</p><ul class="plain">{cites}</ul></div></div>')
    det = [n for n in nug if _det(n)]
    l1_body = (f'<p>결정적으로 비교할 수 있는 너깃 {len(det)}개 / 전체 {len(nug)}개.</p>'
               + "".join(f'<p style="margin:0">{e(n.get("value"))}{" " + e(n["unit"]) if n.get("unit") else ""}: {chip(vt.get(verd.get(n["nid"]), "미판정"), vk.get(verd.get(n["nid"]), "off"))}</p>' for n in det)
               + (f'<p class="verdict {kind}" style="margin-top:.4rem">여기서 판정이 끝났습니다.</p>' if j.get("decided_at") == "L1" else
                  '<p class="muted" style="margin-top:.4rem">값만으로 결정하지 못해 다음 층으로 넘겼습니다.</p>'))
    l2_body = (f'<p>필수 너깃 재현율 {pct(j.get("vital_recall"))}, 근거 없는 주장 {e(j.get("unsupported_claims", 0))}개.</p>'
               + "".join(chip(f'{n["nid"]} {vt.get(n["verdict"], n["verdict"])}', vk.get(n["verdict"], "off")) for n in j.get("nuggets", [])))
    ce = j.get("citation_entails")
    l3_body = (f'<p>인용한 청크가 필수 너깃을 {"뒷받침합니다" if ce else "뒷받침하지 않습니다" if ce is False else "판정하지 못했습니다"}.</p>'
               + (f'<p>기권 판정: {chip("올바른 기권" if j.get("abstain_ok") else "기권 실패", "ok" if j.get("abstain_ok") else "bad")}</p>' if j.get("abstain_ok") is not None else ""))
    bodies = [l1_body, l2_body, l3_body]
    titles = ["L1 결정적 정규화", "L2 필수 너깃과 무근거 주장", "L3 인용이 너깃을 뒷받침하는지"]
    skipped = '<p class="muted">앞 층에서 판정이 끝나 거치지 않았습니다.</p>'
    items = []
    for k in range(3):
        did = k < ran
        state = "off" if not did else (kind if k == ran - 1 else "ok")
        items.append(f'<li><div class="item"><span class="node {state}">{LAYERS[k]}</span><div class="body"><h3 style="font-size:1rem;margin:0">{titles[k]}</h3>'
                     f'{bodies[k] if did else skipped}</div></div></li>')
    layers = f'<ol class="rail layers">{"".join(items)}</ol>'
    verdict_word = {"ok": "통과", "bad": "실패", "wait": "채점 보류"}[kind]
    result = (f'<p class="verdict {kind}" style="font-size:1.125rem;margin:.8rem 0 .2rem">{verdict_word}: {e(j.get("decided_at"))}에서 판정</p>'
              f'<p class="muted">{e(j.get("notes", ""))} 상태 예측 {e(j.get("state_pred"))}, 기대 상태와 {"일치" if j.get("state_ok") else "불일치"}.'
              f'{" 채점 결함 플래그가 켜져 있습니다." if j.get("f1_flag") or (a or {}).get("f1_flag") else ""}</p>')
    na = {"F3", "F4"} | ({"F2"} if sysname == "rag" else set())
    wf, stopped = [], False
    for code, name, why, applies in FSTAGES:
        if code in na and sysname == "rag" or (code in ("F3", "F4") and sysname == "rag"):
            wf.append(f'<li class="skip"><b>{code}</b><span>{name}. 온톨로지가 없어 해당하지 않습니다.</span><span class="st">해당 없음</span></li>')
        elif stopped:
            wf.append(f'<li class="skip"><b>{code}</b><span>{name}</span><span class="st">거치지 않음</span></li>')
        elif cause == code:
            wf.append(f'<li class="stop"><b>{code}</b><span>{name}. {why}</span><span class="st">여기서 중단</span></li>')
            stopped = True
        else:
            wf.append(f'<li class="pass"><b>{code}</b><span>{name}</span><span class="st">문제 없음</span></li>')
    fl = f'<p class="muted" style="margin-top:.5rem">{e(_why(a, j))}</p>' if cause not in ("PASS", "UNGRADED") and _why(a, j) else ""
    if cause == "PASS":
        wfh = '<h3 style="margin-top:1.4rem">실패 원인 귀속</h3><p class="muted">통과한 답이라 귀속할 실패가 없습니다.</p>'
    elif cause == "UNGRADED":
        wfh = '<h3 style="margin-top:1.4rem">실패 원인 귀속</h3><p class="muted">채점기가 판정하지 못해(UNGRADED) 원인을 귀속하지 않습니다. 정확도 분모에서도 빠집니다.</p>'
    else:
        wfh = (f'<h3 style="margin-top:1.4rem">실패 원인 귀속</h3><p class="sub">가장 이른 단계에서 멈춥니다. F1(채점 결함)은 단계가 아니라 별도 표시입니다.</p>'
               f'<ol class="waterfall">{"".join(wf)}</ol>{fl}')
    return (f'<div class="pane sheet" id="case-{i}" role="tabpanel" aria-labelledby="case-tab-{i}" data-pane-of="cases">'
            f'{head}{versus}<h3 style="margin-top:1.4rem">채점</h3>{layers}{result}{wfh}</div>')


TIER_LABEL = {
    "cr_true": "어휘 적합률 (CR_true)", "ontoclean_violations": "OntoClean 위반", "acyclic": "클래스 순환 없음", "lir_star": "정의 명시율 (LIR*)",
    "avr": "추상 클래스 직속 위반율 (AVR)", "gts": "GTS", "root_domain_share": "루트 도메인 점유율", "u_prop_given_class": "속성 효용 U(prop|class)",
    "description_dump_rate": "description 덤핑률", "alias_resolution_rate": "별칭 해소율", "orphan_rate": "고아 비율",
    "cross_doc_entity_rate": "교차 문서 엔티티 비율", "cross_doc_jaccard": "문서 쌍 Jaccard", "lcwa_wiring": "LCWA 배선",
    "tsc_typed": "타입 클레임 비율 (TSC_typed)", "citation_overrun": "인용 길이 초과", "unmodeled_condition_rate": "미모델링 조건 비율",
}


def fmt_metric(v) -> str:
    if isinstance(v, bool):
        return "예" if v else "아니오"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:.4g}"
    if isinstance(v, dict):
        if "generated" in v:
            return f"생성 {v['generated']}, 승인 {v.get('approved', 0)}, 읽기 경로 {'있음' if v.get('read_path') else '없음'}"
        if "paired_min" in v:
            return f"쌍 최소 {v['paired_min']:.3g}, 최대 {v['paired_max']:.3g}"
        return ", ".join(f"{k} {fmt_metric(x)}" for k, x in v.items() if not isinstance(x, (dict, list)))
    return str(v)


def _tier_table(tier: dict, real: bool) -> str:
    ts = sys_order(tier["systems"])
    metrics = list(dict.fromkeys(m for s in ts for m in tier["systems"][s]))
    head = "".join(f"<th>{e(s)}</th>" for s in ts)
    rows = ""
    for m in metrics:
        first = next(tier["systems"][s][m] for s in ts if m in tier["systems"][s])
        items = (first.get("detail") or {}).get("items") if isinstance(first.get("detail"), dict) else None
        det = (f'<details><summary>정의 보기</summary><p class="muted" style="margin:.3rem 0 0">{e(first.get("definition", ""))}</p>'
               + (f'<ul class="plain muted">{"".join("<li>" + e(i) + "</li>" for i in items)}</ul>' if items else "") + "</details>")
        cells = ""
        for s in ts:
            x = tier["systems"][s].get(m)
            thr = e((x or {}).get("threshold", "")).replace("&gt;=", "≥").replace("&lt;=", "≤").replace("==", "=")
            cells += ("<td>—</td>" if not x else f'<td>{e(fmt_metric(x["value"]))} {chip("충족" if x["pass"] else "미달", "ok" if x["pass"] else "bad")}<br><small class="muted">기준 {thr}</small></td>')
        rows += f'<tr><td><b>{e(TIER_LABEL.get(m, m))}</b><br><small class="muted">{e(m)}</small>{det}</td>{cells}</tr>'
    return (f'<div class="tablewrap" role="region" aria-label="구조 게이트 지표" tabindex="0"><table><thead><tr><th>지표</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>')


def eval_page(d: dict, force_demo: bool = False) -> str:
    cases = _cases(d) if not force_demo and d["judged"] else []
    is_demo = force_demo or not cases
    if is_demo:
        cases = demo.eval_cases()
        for c in cases:
            c["cause"] = "PASS" if c["judged"].get("pass") is True else (c["attr"] or {}).get("cause")
        systems = ["v1", "v2", "rag"]
    else:
        systems = sys_order([s for s, _ in d["runs"]] + [s for s, _ in d["judged"]])
    tier = d["tier_a"] if (d["tier_a"] and not force_demo) else demo.tier_a()
    tier_real = bool(d["tier_a"]) and not force_demo
    pick = "".join(f'<button type="button" role="tab" id="case-tab-{i}" data-for="case-{i}" aria-selected="{"true" if i == 0 else "false"}">'
                   f'{e(c["dataset"]["qid"])} {e(c["judged"]["system"])} {"통과" if c["judged"].get("pass") else "보류" if c["judged"].get("pass") is None else "실패 " + e(c.get("cause", ""))}</button>'
                   for i, c in enumerate(cases))
    cs = "".join(_case_html(i, c) for i, c in enumerate(cases))
    sysrows = "".join(f'<tr><td><b>{e(s)}</b></td><td>{e(SYS_DESC.get(s, "사용자가 연결한 시스템. HttpSystem 어댑터로 붙습니다."))}</td></tr>' for s in systems)
    regime = ('<div class="two even"><div class="note"><h3>Offline</h3><p>서비스 제한을 풀고(상한 60초) 모든 문항을 분모에 둡니다. 시스템이 얼마나 아는지를 잽니다. 구조 필수성과 ablation은 이 값만 씁니다.</p></div>'
              '<div class="note"><h3>Online</h3><p>운영 제한 2.7초를 그대로 둡니다. p95, 폴백률, 3초 안에 폴백 없이 맞힌 비율을 봅니다. 속도만 맞춘 폴백은 통과가 아닙니다. 두 값은 합치지 않습니다.</p></div></div>')
    tier_note = ('<p class="sub">이 표는 실제 <code>gate_tierA.json</code> 값입니다. 온톨로지를 쓰는 시스템만 해당하고, 기준값은 초안입니다.</p>' if tier_real
                 else '<p class="sub">예시 값입니다. 온톨로지를 쓰는 시스템만 해당하고, 기준값은 초안입니다.</p>')
    ta = f'<section><h2>구조 게이트는 LLM 없이 잽니다</h2>{tier_note}{_tier_table(tier, tier_real)}</section>'
    body = (
        '<div class="wrap"><header class="top"><h1>답 하나가 채점되고 원인이 가려지는 과정</h1>'
        '<p class="lead">시스템이 낸 답 하나를 세 층으로 채점하고, 틀렸다면 어느 단계에서 깨졌는지 가려내는 과정을 실제 기록으로 따라갑니다.</p></header>'
        f'<section class="first"><h2 class="sr">답변 하나 따라가기</h2><div class="pick" role="tablist" data-tabs data-panes="cases" aria-label="답변 고르기">{pick}</div>{cs}</section>'
        f'<section><h2>두 체제로 따로 돌립니다</h2>{regime}</section>'
        f'<section><h2>비교하는 시스템</h2><div class="tablewrap flat"><table><tbody>{sysrows}</tbody></table></div></section>{ta}'
        '<section><h2>읽을 때 알아 둘 것</h2><div class="two even"><div class="note warn"><h3>점수는 보정 전입니다</h3><p>사람 라벨로 보정하지 않았습니다. 채점기 편향이 구간에 들어 있지 않습니다.</p></div>'
        '<div class="note warn"><h3>채점기와 응답 모델이 같은 계열입니다</h3><p>응답 시스템은 모두 Sonnet이고 채점도 Sonnet 계열이라 자기 선호가 섞일 수 있습니다.</p></div></div></section></div>')
    return shell(title="평가 파이프라인 | 평가 데이터셋 v2", current="eval_pipeline.html", body=body, demo=is_demo, foot=foot_html(is_demo))


# ── page 3: results ──────────────────────────────────────────────────────────
TIER_NOTE = "Tier 배정용 고정 검증 조건(BM25 상위 5개 청크 + Haiku 리더)에서 풀리지 않은 문항"


def _tiers(sv: dict) -> list[str]:
    ks = {k for b in sv.values() for k in (b.get("by_tier") or {}) if k.isdigit()}
    return sorted(ks, key=int)


def _regime_block(res: dict, g: str) -> str:
    systems = sys_order(res["systems"])
    ref = "rag" if "rag" in systems else None
    sv = {s: res["systems"][s].get(g) or {} for s in systems}
    head = "".join(f"<th>{e(s)}</th>" for s in systems)
    rows = []

    def row(label, getter, extra=None):
        base = getter(sv[ref]) if ref else None
        cs = "".join(f"<td>{acc_html(getter(sv[s]), base if ref and s != ref else None, extra(sv[s]) if extra else '')}</td>" for s in systems)
        rows.append(f"<tr><th scope='row'>{e(label)}</th>{cs}</tr>")

    def boot(b):
        cb = b.get("cluster_bootstrap")
        return f"문서 군집 부트스트랩 {cb[0] * 100:.0f} ~ {cb[1] * 100:.0f}" if cb else ""

    row("전체", lambda b: b if b.get("accuracy") is not None else None, boot)
    for t in _tiers(sv):
        row(f"Tier {t}", lambda b, t=t: (b.get("by_tier") or {}).get(t))
    for a, (nm, _) in ARCH.items():
        if any(a in (sv[s].get("by_archetype") or {}) for s in systems):
            row(f"{a} {nm}", lambda b, a=a: (b.get("by_archetype") or {}).get(a))
    notes = []
    for s in systems:
        b = sv[s]
        if b.get("n_ungraded") or b.get("n_missing_judgement"):
            notes.append(f'{s}: 채점 보류 {b.get("n_ungraded", 0)}문항은 분모에서 뺐고, 판정이 없는 문항 {b.get("n_missing_judgement", 0)}개')
    note = f'<p class="sub" style="margin-top:.5rem">{e("; ".join(notes))}.</p>' if notes else ""
    return (f'<div class="on-{g}"><p class="swipe">표를 좌우로 밀면 다른 시스템 열이 보입니다.</p><div class="tablewrap sticky" role="region" aria-label="{REGIMES[g]} 정확도 표, 가로로 스크롤할 수 있습니다" tabindex="0">'
            f'<table><thead><tr><th>{REGIMES[g]}</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>{note}</div>')


def paired_interval(res: dict, g: str, name: str):
    """(value, lo, hi) for `<left>_minus_rag`: value from aggregate's delta, interval a paired normal approximation
    from the 0→1 / 1→0 qid lists (aggregate.py writes no interval). None when the inputs are missing."""
    v = ((res.get("delta") or {}).get(g) or {}).get(name)
    if v is None:
        return None
    left = name.split("_minus_")[0]
    tr = (((res.get("transitions") or {}).get(g) or {}).get(f"{left}_vs_rag")) or {}
    b, c = len(tr.get("0_to_1") or []), len(tr.get("1_to_0") or [])
    ns = [((res["systems"].get(s) or {}).get(g) or {}).get("n") for s in (left, "rag")]
    n = min([x for x in ns if x] or [0])
    if not n:
        return v, None, None, (b, c)
    se = max(b + c - (b - c) ** 2 / n, 0) ** .5 / n
    return v, v - 1.96 * se, v + 1.96 * se, (b, c)


def _delta_html(res: dict, g: str) -> str:
    out = []
    for name in ("v2_minus_rag", "v1_minus_rag"):
        x = paired_interval(res, g, name)
        if not x:
            continue
        v, lo, hi, (b, c) = x
        sc = lambda z: (max(-0.5, min(0.5, z)) + .5) * 100
        sep = lo is not None and (lo > 0 or hi < 0)
        klass = ("pos" if v > 0 else "neg") if sep else "zero"
        band = f'<i style="left:{sc(lo):.1f}%;width:{sc(hi) - sc(lo):.1f}%"></i>' if lo is not None else ""
        label = name.replace("_minus_", " − ")
        out.append(
            f'<div class="row delta-row"><span class="lab"><b>{e(label)}</b></span>'
            f'<div class="meter delta" role="img" aria-label="{e(label)} {v * 100:+.1f}%p">{band}<span class="zerotick"></span><u style="left:{sc(v):.1f}%"></u></div>'
            f'<span class="val {klass}">{v * 100:+.1f}%p'
            + (f' <small class="muted">({lo * 100:+.0f} ~ {hi * 100:+.0f})</small>' if lo is not None else "") + '</span></div>'
            f'<p class="sub delta-note">같은 문항에서 오답이 정답으로 바뀐 것 {b}개, 정답이 오답으로 바뀐 것 {c}개.</p>')
    note = ('<p class="sub">구간은 문항 쌍체 정규근사입니다(오답→정답과 정답→오답 개수에서 계산). 0을 지나면 차이가 있다고 말하지 않습니다.</p>' if out else "")
    return f'<div class="rows on-{g}">{"".join(out)}{note}</div>' if out else ""


def _latency(res: dict) -> str:
    systems = sys_order(res["systems"])
    out = ""
    for g in REGIMES:
        rows = ""
        for s in systems:
            b = res["systems"][s].get(g) or {}
            la = b.get("latency") or {}
            rows += (f'<tr><th scope="row">{e(s)}</th><td class="n">{ms(la.get("p50_ms"))}</td><td class="n">{ms(la.get("p95_ms"))}</td>'
                     f'<td class="n">{pct(la.get("within_3s_rate"))}</td><td class="n">{pct(b.get("fallback_rate"), 1)}</td>'
                     f'<td class="n">{pct(b.get("correct_within_3s_no_fallback"))}</td></tr>')
        out += (f'<div class="tablewrap sticky on-{g}" role="region" aria-label="{REGIMES[g]} 속도와 폴백 표" tabindex="0"><table><thead><tr><th>{REGIMES[g]}</th><th class="n">p50</th><th class="n">p95</th>'
                f'<th class="n">3초 이내</th><th class="n">폴백률</th><th class="n">3초 안에 폴백 없이 정답</th></tr></thead><tbody>{rows}</tbody></table></div>')
    return out


FCOLOR = {"F0": "#D7263D", "F2": "#C98A00", "F3": "#1F5FBF", "F4": "#7F9BD0", "F5": "#8A94A6", "F6": "#14213D"}
FNAME = {c: n for c, n, _, _ in FSTAGES}


def _attr(res: dict) -> str:
    systems = sys_order(res["systems"])
    out = ""
    for g in REGIMES:
        rows = ""
        for s in systems:
            at = {k: v for k, v in ((res["systems"][s].get(g) or {}).get("attribution") or {}).items() if k != "PASS" and v}
            tot = sum(at.values()) or 1
            segs = "".join(f'<i style="--p:{v / tot * 100:.1f}%;background:{FCOLOR.get(k, "#4A5672")}"></i>' for k, v in at.items())
            cnt = "".join(f'<li>{e(k)} {e(FNAME.get(k, ""))} <b>{v}</b></li>' for k, v in at.items()) or '<li class="muted">실패 없음</li>'
            rows += (f'<div class="attr-row"><b class="attr-sys">{e(s)}</b><div class="stack" role="img" aria-label="{e(s)} 실패 원인 비율">{segs}</div>'
                     f'<ul class="attr-list">{cnt}</ul></div>')
        leg = "".join(f'<span style="--c:{FCOLOR[c]}">{c} {n}</span>' for c, n, _, _ in FSTAGES)
        out += f'<div class="on-{g}"><div class="attr">{rows}</div><div class="legend">{leg}</div></div>'
    return out


def _docs(res: dict) -> str:
    systems = sys_order(res["systems"])
    docs = sorted({dd for s in systems for g in REGIMES for dd in ((res["systems"][s].get(g) or {}).get("by_doc") or {})})
    if not docs:
        return ""
    out = ""
    for g in REGIMES:
        rows = ""
        for dd in docs:
            cs = "".join(f"<td>{acc_html(((res['systems'][s].get(g) or {}).get('by_doc') or {}).get(dd))}</td>" for s in systems)
            rows += f"<tr><th scope='row'>{e(dd)}</th>{cs}</tr>"
        out += (f'<div class="tablewrap sticky on-{g}" role="region" aria-label="{REGIMES[g]} 문서별 정확도 표" tabindex="0"><table><thead><tr><th>{REGIMES[g]}</th>'
                f'{"".join(f"<th>{e(s)}</th>" for s in systems)}</tr></thead><tbody>{rows}</tbody></table></div>')
    return out


def _headline(res: dict) -> str:
    out = []
    for g in REGIMES:
        x = paired_interval(res, g, "v2_minus_rag")
        if not x:
            out.append(f'<span class="on-{g}">{REGIMES[g]}에서 v2와 rag의 차이는 아직 계산되지 않았습니다.</span>')
            continue
        v, lo, hi, _ = x
        t3 = lambda s: cell(((((res["systems"].get(s) or {}).get(g)) or {}).get("by_tier") or {}).get("3"))
        a, b = t3("v2"), t3("rag")
        sep = lo is not None and (lo > 0 or hi < 0)
        same = round(abs(v) * 100) == 0
        gap = "rag와 같습니다" if same else f'rag보다 {abs(v) * 100:.0f}%p {"높습니다" if v > 0 else "낮습니다"}'
        s = (f'{REGIMES[g]}에서 v2의 정확도는 {gap}'
             f'{"" if sep or same else " (구간이 0을 지나므로 차이가 있다고 말할 수 없습니다)"}.')
        if a and b and a["value"] is not None and b["value"] is not None:
            s += f' {TIER_NOTE}으로 정한 Tier 3만 보면 v2 {pct(a["value"])}, rag {pct(b["value"])}입니다.'
        out.append(f'<span class="on-{g}">{e(s)}</span>')
    return " ".join(out)


def results_page(d: dict, force_demo: bool = False) -> str:
    res = None if force_demo else d["results"]
    is_demo = res is None
    if is_demo:
        res = demo.results()
    uncal = res.get("calibration", "미보정") == "미보정" and not res.get("calibrated", False)
    first = next(iter(next(iter(res["systems"].values())).values()), {})
    nq = (first.get("n") or 0) + (first.get("n_ungraded") or 0)
    body = (
        '<div class="wrap"><header class="top"><h1>같은 문항, 같은 채점으로 시스템을 비교합니다</h1>'
        f'<p class="lead">{_headline(res)}</p>'
        f'<p style="margin-top:1rem">{"<span class=uncal>미보정</span> 사람 라벨로 보정하지 않은 값입니다. " if uncal else ""}'
        '<span class="seg" data-regime-switch role="group" aria-label="체제"><button type="button" data-r="offline" aria-pressed="true">Offline</button>'
        '<button type="button" data-r="online" aria-pressed="false">Online</button></span></p></header>'
        f'<section class="first" id="matrix"><h2>유형별 정확도</h2><p class="sub">점이 값, 연한 띠가 95% 구간(Wilson)입니다. 표를 좌우로 밀면 시스템 열이 더 보입니다. rag와 구간이 겹치지 않을 때만 차이를 적습니다.</p>'
        f'{_regime_block(res, "offline")}{_regime_block(res, "online")}</section>'
        f'<section><h2>온톨로지가 더한 몫</h2><p class="sub">같은 문항에서 v2(또는 v1)와 rag의 정답 여부 차이입니다. 0보다 작으면 rag가 낫습니다.</p>'
        f'{_delta_html(res, "offline")}{_delta_html(res, "online")}</section>'
        f'<section><h2>속도와 폴백</h2><p class="sub">Online은 운영 제한 2.7초를 그대로 둔 값입니다. 정확도와 합치지 않고 따로 봅니다.</p>{_latency(res)}</section>'
        f'<section><h2>틀린 문항은 어디서 깨졌나</h2><p class="sub">가장 이른 깨진 단계 기준이고, 개수는 막대 옆에 적었습니다.</p>{_attr(res)}</section>'
        + (f'<section><h2>문서별 정확도</h2><p class="sub">문항 수가 적은 문서는 구간이 넓습니다.</p>{_docs(res)}</section>' if _docs(res) else "")
        + '<section><h2>이 결과의 한계</h2><div class="cols3">'
        '<div class="note warn"><h3>보정 전 점수</h3><p>PPI 보정과 사람 라벨이 없습니다. 구간은 표본 변동만 담고 채점기 편향은 담지 않습니다.</p></div>'
        '<div class="note warn"><h3>사람 검증 없음</h3><p>데이터셋 G5가 대기 상태이고, 출제와 채점과 응답이 모두 모델입니다. 응답 시스템과 채점기가 같은 Sonnet 계열입니다.</p></div>'
        '<div class="note"><h3>범위 밖</h3><p>Tier-B 충실도, 2×5 전체 ablation, PPI 보정은 이번에 하지 않았습니다.</p></div></div>'
        '<h3 style="margin-top:1.4rem">후속 과제 후보</h3><ul><li>Online에서 가장 큰 손실이 타임아웃(F0)인지 확인하고 마감 처리를 손봅니다.</li>'
        '<li>양쪽 근거를 보고도 충돌을 표시하지 못하는 경우(F6)를 줄입니다.</li><li>근거 팩에 못 들어오는 검색 누락(F5)을 줄입니다.</li></ul>'
        f'<p class="muted">앞의 후속 과제는 이전 58문항 감사(보고서 Finding 6)에서 나온 가설이고, 이 결과로 확인된 것이 아닙니다.</p></section></div>')
    man = d.get("manifest") or {}
    extra = f"<p>문항 {nq}개, 데이터셋 해시 {e(str(man.get('dataset_sha256', '—'))[:16])}.</p>"
    return shell(title="결과 비교 | 평가 데이터셋 v2", current="results.html", body=body, demo=is_demo, foot=foot_html(is_demo, extra))


# ── driver ───────────────────────────────────────────────────────────────────
def build_all(out_dir="out/eval2", docs_dir="docs/eval2", demo_mode: bool | None = None) -> list[Path]:
    d = load(Path(out_dir))
    force = bool(demo_mode)
    pages = {"dataset_pipeline.html": dataset_page(d, force), "eval_pipeline.html": eval_page(d, force), "results.html": results_page(d, force)}
    outp = Path(docs_dir)
    outp.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, html in pages.items():
        p = outp / name
        p.write_text(html, encoding="utf-8")
        paths.append(p)
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the three EVAL2 HTML pages")
    ap.add_argument("--out", default="out/eval2")
    ap.add_argument("--docs", default="docs/eval2")
    ap.add_argument("--demo", action="store_true", help="force contract-shaped fake data")
    a = ap.parse_args(argv)
    for p in build_all(a.out, a.docs, a.demo):
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
