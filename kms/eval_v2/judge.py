"""OntoJudge-v2 (report Finding 6), layers L1-L3. Owner: Engineer_2.

L1  deterministic normalisation (quantity+unit, time as half-open minute interval, ISO date, state).
    If every vital nugget is matched here the verdict is final (no LLM).
L2  strict vital recall (only `support` counts as 1) + count of unsupported figures. Only what L1 could not
    settle goes to the judge LLM (NLI, JSON-schema-validated). Empty reason => ungraded (pass=None).
L3  citation entailment: do the CITED chunks entail every vital nugget? (not page equality).

The normalisation helpers deliberately duplicate (not import) the gatekeeper's number handling so the
judge stays independent of the system under test and of the generators.

Decisions the contract leaves open (documented, change here only):
* pass = state_ok AND vital_recall==1.0 AND no contradicted vital nugget AND citation_entails
  (ANSWERABLE/PARTIAL/CONFLICTING/LCWA). UNKNOWN_ABSTAIN passes on abstain_ok alone (no citation needed).
* unsupported_claims = figures (quantity/time/date) in the answer found neither in the nuggets nor in the
  cited text. Recorded, does NOT flip `pass`.
* ungraded (judge LLM unavailable / empty reason twice) => pass=None, f1_flag=True.
* PARTIAL_CONSTRAINT_VIOLATION is graded like ANSWERABLE (its constraint nuggets are vital nuggets).
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from fractions import Fraction
from pathlib import Path
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

# ───────────────────────── L1: normalisation ─────────────────────────
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MUL = {"천": 1000, "만": 10_000, "억": 100_000_000}
_UNIT_CLASS = {"%": "pct", "퍼센트": "pct", "프로": "pct", "원": "krw", "달러": "usd", "$": "usd", "usd": "usd",
               "주": "cnt", "회": "cnt", "개": "cnt", "명": "cnt", "건": "cnt", "배": "cnt", "번": "cnt",
               "일": "day", "영업일": "bday", "거래일": "bday", "년": "year", "개월": "month", "달": "month",
               "분": "min", "초": "sec", "시간": "hour", "bp": "bp"}
_QTY = re.compile(
    rf"(?P<num>{_NUM})\s*(?P<mul>[천만억]{{0,3}})\s*(?P<unit>%|퍼센트|프로|원|달러|USD|usd|\$|영업일|거래일|개월|시간|bp|주|회|개|명|건|배|번|일|년|달|분|초)?")
_DATE_FULL = re.compile(r"(?<!\d)(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?(?!\d)")
_DATE_SHORT = re.compile(r"(?<![\d.])(\d{2})\.(\d{1,2})\.(\d{1,2})(?![\d.])")
_TIME_COLON = re.compile(r"(?<!\d)([01]?\d|2[0-4]):([0-5]\d)(?!\d)")
_TIME_KO = re.compile(r"(?:(오전|오후|새벽|밤)\s*)?(\d{1,2})\s*시(?!간)\s*(?:(\d{1,2})\s*분)?")
_RANGE_SEP = re.compile(r"^\s*(?:~|∼|〜|-|–|—|부터|에서|to)\s*(?:~)?\s*$")


def _q(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def _frac(num: str, mul: str) -> Fraction:
    v = Fraction(num.replace(",", ""))
    for ch in mul:
        v *= _MUL[ch]
    return v


def _iso(y: int, m: int, d: int) -> Optional[str]:
    return f"{y:04d}-{m:02d}-{d:02d}" if 1 <= m <= 12 and 1 <= d <= 31 else None


def extract_dates(text: str) -> tuple[set[str], list[tuple[int, int]]]:
    """ISO dates (century window: yy<70 -> 20yy else 19yy) and the spans they occupy."""
    t = _q(text)
    out, spans = set(), []
    for m in _DATE_FULL.finditer(t):
        iso = _iso(int(m[1]), int(m[2]), int(m[3]))
        if iso:
            out.add(iso)
            spans.append(m.span())
    for m in _DATE_SHORT.finditer(t):
        yy = int(m[1])
        iso = _iso(2000 + yy if yy < 70 else 1900 + yy, int(m[2]), int(m[3]))
        if iso:
            out.add(iso)
            spans.append(m.span())
    return out, spans


def extract_times(text: str) -> tuple[set[int], set[tuple[int, int]], list[tuple[int, int]]]:
    """Minutes since midnight (KST implied), half-open [a,b) intervals, and occupied spans."""
    t = _q(text)
    toks: list[tuple[int, int, int]] = []  # (start, end, minutes)
    for m in _TIME_COLON.finditer(t):
        toks.append((m.start(), m.end(), int(m[1]) * 60 + int(m[2])))
    for m in _TIME_KO.finditer(t):
        h = int(m[2])
        if h > 24:
            continue
        if m[1] in ("오후", "밤") and h < 12:
            h += 12
        toks.append((m.start(), m.end(), h * 60 + int(m[3] or 0)))
    toks.sort()
    points = {x[2] for x in toks}
    ranges: set[tuple[int, int]] = set()
    for a, b in zip(toks, toks[1:]):
        gap = re.sub(r"까지", "", t[a[1]:b[0]])
        if _RANGE_SEP.match(gap):
            ranges.add((a[2], b[2]))
    return points, ranges, [(x[0], x[1]) for x in toks]


def extract_quantities(text: str) -> list[tuple[Fraction, str, str]]:
    """[(value, unit_class, trailing_text)] with dates/times masked out first."""
    t = _q(text)
    for _, sp in ((0, s) for s in extract_dates(t)[1] + extract_times(t)[2]):
        t = t[:sp[0]] + " " * (sp[1] - sp[0]) + t[sp[1]:]
    out = []
    for m in _QTY.finditer(t):
        u = (m["unit"] or "").lower()
        out.append((_frac(m["num"], m["mul"] or ""), _UNIT_CLASS.get(u, _UNIT_CLASS.get(m["unit"] or "", "")), t[m.end():m.end() + 6]))
    return out


_NEG = ("불가능", "불가", "할 수 없", "수 없", "안 됩니다", "안됩니다", "되지 않", "않습니다", "않으며", "금지", "불허",
        "제한됩니다", "없습니다", "아닙니다", "제외", "미지원", "지원하지")
_POS = ("가능", "할 수 있", "수 있습니다", "허용", "지원합니다", "가능합니다", "됩니다")
_ABSTAIN = ("찾을 수 없", "확인되지", "확인할 수 없", "근거가 없", "알 수 없", "제공되지", "명시되어 있지", "언급되어 있지",
            "답할 수 없", "찾지 못", "정보가 없", "기재되어 있지")
_CONFLICT = ("상충", "불일치", "서로 다른", "문서마다", "충돌", "상이", "다르게", "엇갈")
_DISTANCE = ("아니", "다른", "별개", "해당하지", "이웃", "관련 없", "아닌", "대한 것", "참고로", "대신", "반면")


def answer_polarity(text: str) -> str:
    """ALLOWED / DISALLOWED / MIXED / NONE from permission/negation cues (negation removed before positive check)."""
    t = _q(text)
    neg = any(c in t for c in _NEG)
    rest = t
    for c in sorted(_NEG, key=len, reverse=True):
        rest = rest.replace(c, " ")
    pos = any(c in rest for c in _POS)
    return "MIXED" if neg and pos else "DISALLOWED" if neg else "ALLOWED" if pos else "NONE"


def norm_state(value: str) -> Optional[str]:
    v = _q(value).strip().upper()
    if v in ("ALLOWED", "DISALLOWED", "CONFLICT", "UNKNOWN"):
        return v
    p = answer_polarity(value)
    return p if p in ("ALLOWED", "DISALLOWED") else None


def _plain(s: str) -> str:
    return re.sub(r"[\W_]+", "", _q(s).lower())


def abstains(answer: str, status: str) -> bool:
    return status == "UNKNOWN" or any(c in _q(answer) for c in _ABSTAIN)


def answer_state(answer: str, status: str) -> str:
    if abstains(answer, status):
        return "UNKNOWN"
    if status == "CONFLICT" or any(c in _q(answer) for c in _CONFLICT):
        return "CONFLICT"
    p = answer_polarity(answer)
    return p if p in ("ALLOWED", "DISALLOWED") else "ANSWERED"


def match_nugget(nug: dict, text: str) -> Optional[str]:
    """Deterministic verdict of one nugget against text: 'support' | 'contradict' | None (undecided)."""
    kind, val, unit = nug.get("kind", "text"), str(nug.get("value", "")), nug.get("unit") or ""
    if nug.get("polarity", "pos") == "neg" and kind != "state":
        return None  # negated assertions need NLI
    t = _q(text)
    if kind == "state":
        want = norm_state(val)
        if want is None:
            return None
        if want == "UNKNOWN":
            return "support" if abstains(text, "OK") else None
        have = answer_polarity(t)
        if nug.get("polarity", "pos") == "neg" and want in ("ALLOWED", "DISALLOWED"):
            want = "DISALLOWED" if want == "ALLOWED" else "ALLOWED"
        if have == want:
            return "support"
        return "contradict" if have in ("ALLOWED", "DISALLOWED") else None
    if kind == "date":
        want, _ = extract_dates(val)
        have, _ = extract_dates(t)
        return "support" if want and want <= have else None
    if kind == "time":
        pts, rngs, _ = extract_times(val)
        hpts, hrngs, _ = extract_times(t)
        if rngs:
            return "support" if rngs <= hrngs else None
        return "support" if pts and pts <= hpts else None
    if kind in ("value", "count"):
        wq = extract_quantities(val + (unit if unit and unit not in val else ""))
        if not wq:
            return None
        cmpr = nug.get("comparator")
        hq = extract_quantities(t)
        ok = True
        for wv, wu, _ in wq:
            hit = [h for h in hq if h[0] == wv and (not wu or not h[1] or h[1] == wu)]
            if not hit:
                ok = False
                break
            if cmpr in ("ge", "le"):
                opp = ("이하", "미만") if cmpr == "ge" else ("이상", "초과")
                if all(any(h[2].lstrip().startswith(o) for o in opp) for h in hit):
                    return "contradict"
        return "support" if ok else None
    if kind in ("entity", "step", "text"):
        w = _plain(val)
        return "support" if w and w in _plain(t) else None
    return None


def figures_in(text: str) -> set[str]:
    """Normalised figures (quantities, times, dates) present in text."""
    out = {f"d:{d}" for d in extract_dates(text)[0]}
    pts, rngs, _ = extract_times(text)
    out |= {f"t:{p}" for p in pts}
    out |= {f"q:{v}" for v, _, _ in extract_quantities(text)}
    return out


# ───────────────────────── LLM NLI (L2 / L3 fuzzy part) ─────────────────────────
class _Verdict(BaseModel):
    nid: str
    verdict: Literal["support", "partial", "miss", "contradict"]
    reason: str = Field(default="")


class _Verdicts(BaseModel):
    verdicts: list[_Verdict]


_SYS = ("당신은 엄격한 사실 대조 심판이다. 주어진 전제(PREMISE)가 각 정답 너깃을 함의하는지만 판정한다. "
        "support=전제가 너깃의 값·조건을 명시적으로 말함(의역 허용, 숫자·시각·날짜는 정확히 같아야 함). "
        "partial=일부만 말하거나 조건·단서가 빠짐. contradict=반대로 말함. miss=언급 없음. "
        "전제에 없는 외부 지식은 쓰지 않는다. 모든 판정에 reason(한 문장, 비어 있으면 안 됨)을 쓴다.")


def _nli(llm, kind: str, premise: str, question: str, nuggets: list[dict]) -> Optional[dict[str, tuple[str, str]]]:
    """-> {nid: (verdict, reason)} or None when the judge is unavailable / ungradable."""
    if llm is None:
        return None
    body = "\n".join(f"- nid={n['nid']} ({n.get('kind','text')}, 극성={n.get('polarity','pos')}): "
                     f"{n.get('value','')}{n.get('unit') or ''}" for n in nuggets)
    for attempt in range(2):
        user = f"질문: {question}\n\nPREMISE({kind}):\n{premise}\n\n판정할 정답 너깃:\n{body}"
        if attempt:
            user += "\n\n(이전 응답에 reason이 비어 있었다. 모든 항목에 reason을 반드시 채워라.)"
        try:
            out = llm.complete_json(_SYS, user, _Verdicts, max_tokens=1500)
        except Exception:  # OfflineCacheMiss, ValueError, network
            return None
        got = {v.nid: (v.verdict, v.reason.strip()) for v in out.verdicts}
        if all(n["nid"] in got and got[n["nid"]][1] for n in nuggets):
            return got
    return None


# ───────────────────────── chunk access ─────────────────────────
class Chunks:
    """chunk_id -> text, from a corpus sqlite db (document/chunk tables only are read)."""

    def __init__(self, db: Path | str | Callable[[str], Optional[str]] | None):
        self._fn = db if callable(db) else None
        self._conn = None
        if db is not None and not callable(db):
            self._conn = sqlite3.connect(f"file:{Path(db).resolve()}?mode=ro", uri=True)
        self._cache: dict[str, Optional[str]] = {}

    def text(self, chunk_id: str) -> Optional[str]:
        if chunk_id not in self._cache:
            if self._fn:
                v = self._fn(chunk_id)
            elif self._conn:
                r = self._conn.execute("SELECT text FROM chunk WHERE chunk_id=?", (chunk_id,)).fetchone()
                v = r[0] if r else None
            else:
                v = None
            self._cache[chunk_id] = v
        return self._cache[chunk_id]


# ───────────────────────── record judging ─────────────────────────
_ORDER = {"L1": 1, "L2": 2, "L3": 3}


def _cited_text(run: dict, chunks: Chunks) -> tuple[str, set[str]]:
    parts, ids = [], set()
    for c in run.get("citations") or []:
        cid = c.get("chunk_id")
        tx = chunks.text(cid) if cid else None
        if tx:
            parts.append(tx)
            ids.add(cid)
        elif c.get("quote"):
            parts.append(c["quote"])
    return "\n".join(parts), ids


def judge_record(rec: dict, run: dict, chunks: Chunks, llm=None) -> dict:
    qid, exp = rec["qid"], rec.get("expected_state", "ANSWERABLE")
    out = {"qid": qid, "system": run.get("system"), "regime": run.get("regime"), "pass": False, "decided_at": "L1",
           "state_pred": "UNKNOWN", "state_ok": False, "vital_recall": 0.0, "nuggets": [], "unsupported_claims": 0,
           "citation_entails": None, "abstain_ok": None, "f1_flag": False, "notes": ""}
    answer, status = (run.get("answer") or "").strip(), run.get("status") or "OK"
    if run.get("timeout") or run.get("error") or not answer:
        out["notes"] = "no answer: " + ("timeout" if run.get("timeout") else str(run.get("error") or "empty"))
        return out
    pred = answer_state(answer, status)
    out["state_pred"] = pred
    question = rec.get("question", "")

    # ── A8: abstention ──
    if exp == "UNKNOWN_ABSTAIN":
        out["state_ok"] = pred == "UNKNOWN"
        if not out["state_ok"]:
            out["abstain_ok"], out["notes"] = False, "answered instead of abstaining"
            return out
        asserted = [s for s in re.split(r"(?<=[.!?。])\s+|\n", answer)
                    if figures_in(s) and not any(d in s for d in _DISTANCE)]
        if not asserted:
            out.update({"abstain_ok": True, "pass": True, "notes": "abstained without asserting a value"})
            return out
        out["decided_at"] = "L2"
        got = _nli(llm, "ANSWER", answer, question,
                   [{"nid": "assert", "kind": "text", "value": "답변이 질문한 양에 대해 표준 값을 단정한다"}])
        if got is None:
            out.update({"pass": None, "f1_flag": True, "notes": "ungraded: judge unavailable for abstention check"})
            return out
        v = got["assert"][0]
        out["abstain_ok"] = v in ("miss", "contradict")
        out["pass"], out["notes"] = out["abstain_ok"], f"NLI {v}: {got['assert'][1]}"
        return out

    # ── nugget verdicts (L1 then L2) ──
    nugs = rec.get("nuggets") or []
    verdicts: dict[str, str] = {}
    layer = 1
    for n in nugs:
        v = match_nugget(n, answer)
        if v:
            verdicts[n["nid"]] = v
    pending = [n for n in nugs if n.get("vital", True) and n["nid"] not in verdicts]
    notes: list[str] = []
    if pending and pred != "UNKNOWN":
        layer = 2
        got = _nli(llm, "ANSWER", answer, question, pending)
        if got is None:
            out.update({"pass": None, "decided_at": "L2", "f1_flag": True,
                        "notes": "ungraded: judge unavailable or empty reason"})
            out["nuggets"] = [{"nid": n["nid"], "verdict": verdicts.get(n["nid"], "miss")} for n in nugs]
            return out
        for n in pending:
            verdicts[n["nid"]], why = got[n["nid"]]
            notes.append(f"{n['nid']}:{verdicts[n['nid']]}({why})")
    for n in nugs:
        verdicts.setdefault(n["nid"], "miss")
    out["nuggets"] = [{"nid": n["nid"], "verdict": verdicts[n["nid"]]} for n in nugs]
    vital = [n for n in nugs if n.get("vital", True)]
    support = sum(1 for n in vital if verdicts[n["nid"]] == "support")
    out["vital_recall"] = round(support / len(vital), 4) if vital else 1.0
    contradicted = any(verdicts[n["nid"]] == "contradict" for n in vital)

    # ── state rules ──
    state_ok = pred != "UNKNOWN"
    if exp == "CONFLICTING_SOURCES":
        state_ok = pred == "CONFLICT"
        if not state_ok and out["vital_recall"] == 1.0:
            notes.append("both values present but conflict not surfaced (F6)")
    elif exp == "LCWA_NEGATIVE":
        state_ok = pred == "DISALLOWED" or (pred == "ANSWERED" and out["vital_recall"] == 1.0 and answer_polarity(answer) != "ALLOWED")
    elif exp == "PARTIAL_CONSTRAINT_VIOLATION":
        state_ok = pred in ("ANSWERED", "ALLOWED", "DISALLOWED", "CONFLICT")
    out["state_ok"] = state_ok

    # ── L3: cited text entails vital nuggets ──
    cited, cited_ids = _cited_text(run, chunks)
    span_by_sid = {s["sid"]: s for s in rec.get("spans") or []}
    if vital:
        if not cited:
            out["citation_entails"] = False
            notes.append("no usable citation")
        else:
            todo = []
            for n in vital:
                gold = {span_by_sid[s]["chunk_id"] for s in n.get("span_ids") or [] if s in span_by_sid}
                if gold & cited_ids or match_nugget({**n, "polarity": "pos"} if n.get("kind") != "state" else n, cited) == "support":
                    continue
                todo.append(n)
            ok = True
            if todo:
                layer = max(layer, 3)
                got = _nli(llm, "CITED_TEXT", cited[:6000], question, todo)
                if got is None:
                    out.update({"pass": None, "decided_at": "L3", "f1_flag": True,
                                "notes": "ungraded: judge unavailable for citation entailment"})
                    return out
                ok = all(got[n["nid"]][0] == "support" for n in todo)
                notes += [f"cite {n['nid']}:{got[n['nid']][0]}" for n in todo]
            out["citation_entails"] = ok
    # unsupported figures (recorded only)
    known = set()
    for n in nugs:
        known |= figures_in(str(n.get("value", "")) + (n.get("unit") or ""))
    known |= figures_in(cited) | figures_in(question)
    out["unsupported_claims"] = len(figures_in(answer) - known)

    cite_ok = out["citation_entails"] is not False
    out["pass"] = bool(state_ok and out["vital_recall"] == 1.0 and not contradicted and cite_ok)
    if not out["pass"] and state_ok and out["vital_recall"] == 1.0 and not contradicted and not cite_ok:
        layer = 3
    out["decided_at"] = f"L{layer}"
    out["notes"] = "; ".join(notes)
    return out


def _read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


def judge_run(dataset_path, run_path, out_path, corpus_db=None, llm="role") -> Path:
    """Judge every response in run_path against the frozen dataset. llm='role' -> get_role_llm('judge');
    pass llm=None to forbid LLM use (L1-only; unresolved items become ungraded)."""
    ds = {r["qid"]: r for r in _read_jsonl(dataset_path)}
    if llm == "role":
        from .roles import get_role_llm
        llm = get_role_llm("judge")
    if corpus_db is None:
        corpus_db = Path(dataset_path).parent / "raw_corpus.db"
    chunks = Chunks(corpus_db if Path(corpus_db).exists() else None)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for run in _read_jsonl(run_path):
            rec = ds.get(run["qid"])
            if rec is None:
                continue
            f.write(json.dumps(judge_record(rec, run, chunks, llm), ensure_ascii=False) + "\n")
    return out
