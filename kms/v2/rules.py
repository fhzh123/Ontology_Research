# v2: domain-neutral offline rules. Do not import kms.v1 from here.
"""Offline extractor for any regulation or manual, not a securities corpus.

Kept patterns: clock times, percents, money, durations (일·개월·년·주·시간),
counts (회·건·차례·번), numbered steps (①, 1.), "항목: 값", and 단/※ caveats
(also 다만/예외). Dropped: document-id→market map, order-type lists, tax lists.

Class ids are the TASKS/V2_BUILD.md examples until E7 commits ``kms/v2/upper.py``:
Quantity, Schedule, Procedure, ProcedureStep, Condition.
``Procedure`` is included because ``hasStep``'s domain is Procedure.
Neutral "항목: 값" text (no measure and no clock) is a ``description`` on
Procedure, or on Condition when the value is a restriction.

Every quote is one contiguous slice of ``chunk.text``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from kms.extract.util import clean
from kms.models import Chunk, ClaimCandidate, EntityRef, Evidence, ExtractionResult, TBox
from kms.v2.canonical import entity_id

# Upper-class ids from TASKS/V2_BUILD.md (E7 example names).
QUANTITY = "Quantity"
SCHEDULE = "Schedule"
PROCEDURE = "Procedure"
STEP = "ProcedureStep"
CONDITION = "Condition"
UPPER = {QUANTITY, SCHEDULE, PROCEDURE, STEP, CONDITION}

_LABEL_HEADERS = {"구분", "항목", "내용", "상세내용", "상세", "비고", "Col1"}
_WEAK_KEYS = {"구분", "항목", "내용", "상세내용", "상세"}
_STOP = {
    "직원", "근로자", "사원", "임직원", "경우", "기준", "대상", "그리고", "또는",
    "해당", "모든", "대한", "위해", "위한", "따라", "따른", "관련", "매월", "매년",
    "매주", "매일", "이번", "저번", "이다", "한다", "있다", "된다", "합니다",
}
_FALLBACK = {"pct": "비율", "money": "금액", "duration": "기간", "count": "횟수"}
_PARTICLES = ("에서", "으로", "부터", "까지", "에게", "은", "는", "을", "를", "의")
_CONNECTIVES = ("하면서", "합니다", "입니다", "됩니다", "하고", "이며", "이고", "해서", "하여", "한다", "이다", "된다")

_SKIP = re.compile(r"^\s*[※*]?\s*(예시|예\)|예를|ex\.|Q\.|A\.)", re.IGNORECASE)
_CLOCK = r"(\d{1,2}):(\d{2})(?::(\d{2}))?"
_RANGE = re.compile(
    rf"(?<![\d:]){_CLOCK}\s*(?:[~∼～\-–—]|부터)\s*(익일|다음날)?\s*{_CLOCK}(?:\s*까지)?(?![\d])"
)
_SINGLE = re.compile(rf"(?<![\d:]){_CLOCK}(?![\d])")
_PCT = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)?)\s*%")
_MONEY = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(만원|억원|천원|원)")
_DUR = re.compile(r"(?<![\d:.,])(\d+(?:\.\d+)?)\s*(개월|년|일|주|시간)")
_COUNT = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)?)\s*(차례|회차|회|건|번)")
_STEP = re.compile(r"^\s*(?:(\d{1,2})\s*[.)]|([①②③④⑤⑥⑦⑧⑨⑩]))\s*(\S.*)$")
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
_KV = re.compile(
    r"^\s*(?:\d{1,2}\s*[.)]\s*|[①②③④⑤⑥⑦⑧⑨⑩]\s*|[-·•]\s*)?"
    r"([A-Za-z가-힣][A-Za-z가-힣0-9()/ ]{0,16}?)\s*[:：]\s*(\S.{0,150})$"
)
_CAVEAT_LINE = re.compile(r"^\s*(?:※\s*|(?:다만|단|예외)\s*[,，:：]\s*|(?:다만|단|예외)\s+)\S")
_CAVEAT_INLINE = re.compile(r"※|(?:다만|단|예외)\s*[,，:：]")
_THRESH = re.compile(
    r"([A-Za-z가-힣]{1,12}\s+)?"
    r"(\d+(?:\.\d+)?)\s*"
    r"(?:개월|만원|억원|천원|년|일|주|시간|차례|회차|회|건|번|%|원)"
    r"(?:간|동안)?"
    r"\s*(이상|이하|초과|미만|이내)"
)
_RESTRICT = re.compile(r"제외|예외|불가|한정|조건|자격|이상|이하|미만|초과|이내|단,|※")
_DATE_DAY = re.compile(r"\d+\s*월\s*$")
_END_HINT = re.compile(r"종료|마감|끝|까지")

_FUNCTIONAL = {"value", "startTime", "endTime", "stepOrder"}
# (doc_id, subject, prop, scope) -> {chunk_id: value_key}. Same-document rows with
# different values get distinct scopes so they are not false conflicts.
_DOC_SLOTS: dict[tuple, dict[str, tuple]] = {}
_HEADER_MEMORY: dict[str, list[str]] = {}


@dataclass
class Seg:
    start: int
    end: int
    text: str


@dataclass
class Ctx:
    chunk: Chunk
    claims: list[ClaimCandidate] = field(default_factory=list)
    part_of: list[tuple[str, str]] = field(default_factory=list)
    seen: set = field(default_factory=set)
    prev: list[ClaimCandidate] = field(default_factory=list)
    cur: list[ClaimCandidate] = field(default_factory=list)
    slots: dict = field(default_factory=dict)


def _num(raw: str) -> float:
    return float(raw.replace(",", ""))


def _nums(s: str) -> set[float]:
    return {float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", s)}


def _clock_ok(h: str, m: str, s: str | None) -> bool:
    if not (0 <= int(h) <= 23 and 0 <= int(m) <= 59):
        return False
    return s is None or 0 <= int(s) <= 59


def _norm_time(h: str, m: str, s: str | None) -> str:
    out = f"{int(h):02d}:{m}"
    return out + (f":{s}" if s else "")


def _strip_particle(word: str) -> str:
    for p in _PARTICLES:
        if word.endswith(p) and len(word) - len(p) >= 2:
            word = word[: -len(p)]
            break
    for p in _CONNECTIVES:
        if word.endswith(p) and len(word) - len(p) >= 2:
            word = word[: -len(p)]
            break
    return word


def _head_label(prefix: str) -> str:
    prefix = clean(prefix)
    prefix = re.sub(r"[\s:：|/]+$", "", prefix)[-40:]
    for _ in range(4):
        m = re.search(r"([A-Za-z가-힣][A-Za-z가-힣0-9]{0,20})$", prefix)
        if not m:
            return ""
        word = _strip_particle(m.group(1))
        if len(word) >= 2 and word not in _STOP and not any(ch.isdigit() for ch in word):
            return word[:24]
        prefix = prefix[: m.start()].rstrip(" :：,/")
    return ""


def _phrase(s: str) -> str:
    """Whitespace-normalised surface text. Keeps 단/※ (clean() would drop ※)."""
    return re.sub(r"\s+", " ", s).strip()


def _kv_parts(text: str) -> tuple[str, str] | None:
    m = _KV.match(text)
    if not m or re.search(r"\d", m.group(1)):
        return None
    key, val = clean(m.group(1)), clean(m.group(2))
    if len(key) < 2 or not val or key in _WEAK_KEYS:
        return None
    return key[:30], val[:150]


def _sched_label(seg: Seg, m: re.Match, key: str, row_label: str, section: str) -> str:
    row = clean(row_label)[:24]
    if row in _LABEL_HEADERS:
        row = ""
    return (
        key
        or _head_label(seg.text[: m.start()])
        or _head_label(seg.text[m.end(): m.end() + 24])
        or row
        or section
        or "시간"
    )


def _section_label(ctx: Ctx) -> str:
    if not ctx.chunk.section_path:
        return ""
    lab = clean(ctx.chunk.section_path[-1])
    lab = re.sub(r"^(?:\d{1,2}\s*[.)]|[①-⑩])\s*", "", lab)
    return lab[:30]


def _kv_key(text: str) -> str:
    parts = _kv_parts(text)
    return parts[0] if parts else ""


def _quote(ctx: Ctx, a: int, b: int) -> str | None:
    text = ctx.chunk.text
    a = max(0, min(a, len(text)))
    b = max(a, min(b, len(text)))
    q = text[a:b].strip()
    if not q or len(q) > 400 or q not in text:
        return None
    return q


def _disambiguate(ctx: Ctx, subj: tuple[str, str], prop: str, scope: str, vkey: tuple) -> str:
    base = (scope or "")[:30]
    chunk = ctx.chunk
    for n in range(0, 40):
        sc = base if n == 0 else f"{base}#{chunk.page}.{chunk.seq}" + (f".{n}" if n > 1 else "")
        local = ctx.slots.get((subj, prop, sc))
        if local is not None and local != vkey:
            continue
        reg = _DOC_SLOTS.setdefault((chunk.doc_id, subj, prop, sc), {})
        other = [v for cid, v in reg.items() if cid != chunk.chunk_id]
        if other and any(v != vkey for v in other) and n == 0:
            continue
        reg[chunk.chunk_id] = vkey
        ctx.slots[(subj, prop, sc)] = vkey
        return sc
    return scope


def add(ctx: Ctx, subj: tuple[str, str], prop: str, a: int, b: int, *, obj: tuple[str, str] | None = None,
        text: str | None = None, num: float | None = None, unit: str | None = None, scope: str = "",
        cond: str | None = None, conf: float = 0.6):
    q = _quote(ctx, a, b)
    if not q or not subj[1]:
        return None
    if text:
        # A truncated literal must not introduce a number the quote does not contain.
        if not _nums(text) <= _nums(q):
            text = q if len(q) <= 150 else None
            if text is None or not _nums(text) <= _nums(q):
                return None
    if prop in _FUNCTIONAL and obj is None:
        scope = _disambiguate(ctx, subj, prop, scope, (text, num, unit))
    key = (subj, prop, obj, text, num, unit, scope, q)
    if key in ctx.seen:
        return None
    ctx.seen.add(key)
    c = ClaimCandidate(
        subject=EntityRef(label=subj[1], class_id=subj[0]), prop_id=prop,
        object=EntityRef(label=obj[1], class_id=obj[0]) if obj else None,
        value_text=text, value_num=num, unit=unit, scope=scope[:40], condition_text=cond,
        evidence=Evidence(chunk_id=ctx.chunk.chunk_id, quote=q), confidence=conf, extractor="rule")
    ctx.claims.append(c)
    ctx.cur.append(c)
    return c


def _widen(seg: Seg, start: int, end: int, label: str) -> tuple[int, int]:
    """Include an adjacent label word so the citation still names the item."""
    tight = start
    if label and label in seg.text[:start]:
        i = seg.text.rfind(label, 0, start)
        if i >= 0 and start - i <= 24:
            start = i
    if end - start > 300:
        start = tight
    return seg.start + start, seg.start + end


# ───────── segment rules ─────────
def _time_rules(ctx: Ctx, seg: Seg, row_label: str, scope: str) -> bool:
    ranges = [m for m in _RANGE.finditer(seg.text) if _clock_ok(m[1], m[2], m[3]) and _clock_ok(m[5], m[6], m[7])]
    occupied = [(m.start(), m.end()) for m in ranges]
    singles = []
    for m in _SINGLE.finditer(seg.text):
        if not _clock_ok(m[1], m[2], m[3]):
            continue
        if any(not (m.end() <= a or m.start() >= b) for a, b in occupied):
            continue
        singles.append(m)
    if not ranges and not singles:
        return False
    key = _kv_key(seg.text)
    section = _section_label(ctx)
    done = False
    for m in ranges:
        label = _sched_label(seg, m, key, row_label, section)
        a, b = _widen(seg, m.start(), m.end(), label if label != "시간" else "")
        subj = (SCHEDULE, label)
        start, end = _norm_time(m[1], m[2], m[3]), _norm_time(m[5], m[6], m[7])
        overnight = m[4]
        if add(ctx, subj, "startTime", a, b, text=start, scope=scope, conf=0.7):
            done = True
        if add(ctx, subj, "endTime", a, b, text=end, scope=scope, cond=overnight, conf=0.7):
            done = True
    for m in singles:
        prefix, suffix = seg.text[: m.start()], seg.text[m.end(): m.end() + 12]
        label = _sched_label(seg, m, key, row_label, section)
        prop = "endTime" if _END_HINT.search(f"{scope} {prefix[-12:]} {suffix}") else "startTime"
        a, b = _widen(seg, m.start(), m.end(), label if label != "시간" else "")
        if add(ctx, (SCHEDULE, label), prop, a, b, text=_norm_time(m[1], m[2], m[3]), scope=scope, conf=0.65):
            done = True
    return done


def _measures(text: str) -> list[tuple[int, int, str, float, str, str]]:
    """(start, end, kind, value, unit, raw_number) non-overlapping, left to right."""
    found: list[tuple[int, int, str, float, str, str]] = []
    for m in _PCT.finditer(text):
        found.append((m.start(), m.end(), "pct", _num(m.group(1)), "%", m.group(1)))
    for m in _MONEY.finditer(text):
        raw = m.group(1) + (m.group(2) or "")
        found.append((m.start(), m.end(), "money", _num(raw), m.group(3), raw))
    for m in _DUR.finditer(text):
        val = _num(m.group(1))
        unit = m.group(2)
        if unit == "년" and val >= 100:
            continue
        if unit == "일" and _DATE_DAY.search(text[max(0, m.start() - 8): m.start()]):
            continue
        found.append((m.start(), m.end(), "duration", val, unit, m.group(1)))
    for m in _COUNT.finditer(text):
        found.append((m.start(), m.end(), "count", _num(m.group(1)), m.group(2), m.group(1)))
    found.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    kept: list[tuple[int, int, str, float, str, str]] = []
    for tok in found:
        if any(not (tok[1] <= a or tok[0] >= b) for a, b, *_ in kept):
            continue
        kept.append(tok)
    kept.sort()
    return kept


def _quantity_rules(ctx: Ctx, seg: Seg, row_label: str, scope: str) -> bool:
    if _SKIP.match(seg.text):
        return False
    t = seg.text
    occupied = [(m.start(), m.end()) for m in _RANGE.finditer(t)]
    toks = [tok for tok in _measures(t) if not any(not (tok[1] <= a or tok[0] >= b) for a, b in occupied)]
    arrow = max(t.rfind("→"), t.rfind("⇒"))
    if arrow > 0 and any(s > arrow for s, *_ in toks):
        toks = [tok for tok in toks if tok[0] > arrow]
    key = _kv_key(t) if len(toks) == 1 else ""
    row = clean(row_label)[:24]
    if row in _LABEL_HEADERS:
        row = ""
    done = False
    for s0, e0, kind, val, unit, raw in toks:
        label = key or _head_label(t[:s0]) or row or _FALLBACK[kind]
        a, b = _widen(seg, s0, e0, label if label not in _FALLBACK.values() else "")
        if add(ctx, (QUANTITY, label), "value", a, b, text=raw, num=val, unit=unit, scope=scope, conf=0.65):
            done = True
    return done


def _step_rule(ctx: Ctx, seg: Seg) -> bool:
    if ctx.chunk.kind == "heading" or _CAVEAT_LINE.match(seg.text) or _RANGE.search(seg.text):
        return False
    m = _STEP.match(seg.text)
    if not m:
        return False
    body = clean(m.group(3))
    plabel = _section_label(ctx) or "절차"
    if len(body) < 6 or body == plabel:
        return False
    n = int(m.group(1)) if m.group(1) else _CIRCLED.index(m.group(2)) + 1
    proc = (PROCEDURE, plabel)
    step = (STEP, f"{plabel} {n}단계")
    add(ctx, proc, "hasStep", seg.start, seg.end, obj=step, conf=0.55)
    if m.group(1):
        add(ctx, step, "stepOrder", seg.start, seg.end, num=float(n), text=str(n), conf=0.6)
    body_off = m.start(3)
    add(ctx, step, "description", seg.start + body_off, seg.end, text=body[:150], conf=0.5)
    ctx.part_of.append((entity_id(*step), entity_id(*proc)))
    return True


def _kv_rule(ctx: Ctx, seg: Seg, scope: str) -> bool:
    if _SKIP.match(seg.text) or _CAVEAT_LINE.match(seg.text):
        return False
    parts = _kv_parts(seg.text)
    if not parts:
        return False
    key, val = parts
    cls = CONDITION if _RESTRICT.search(key + " " + val) else PROCEDURE
    return bool(add(ctx, (cls, key), "description", seg.start, seg.end, text=val, scope=scope, conf=0.5))


def _field_rule(ctx: Ctx, seg: Seg, row_label: str, scope: str) -> bool:
    """Table cell whose row label is the item and whose text is the value."""
    label = clean(row_label)[:30]
    val = clean(seg.text)
    if not label or label in _LABEL_HEADERS or not val or len(val) > 80:
        return False
    if re.fullmatch(r"[-–—~∼.:：]+", val):
        return False
    cls = CONDITION if _RESTRICT.search(val) else PROCEDURE
    return bool(add(ctx, (cls, label), "description", seg.start, seg.end, text=val[:150], scope=scope, conf=0.45))


def _bind_condition(ctx: Ctx, targets: list[ClaimCandidate], phrase: str, a: int, b: int):
    phrase_c = _phrase(phrase)[:120]
    if len(phrase_c) < 2:
        return
    cond = (CONDITION, phrase_c[:80])
    add(ctx, cond, "description", a, b, text=phrase_c, conf=0.6)
    for c in targets:
        if c.subject.class_id == CONDITION or c.prop_id in {"hasCondition", "hasQuantity"}:
            continue
        if not c.condition_text:
            c.condition_text = phrase_c[:200]
        subj = (c.subject.class_id, c.subject.label)
        if c.subject.class_id == QUANTITY and c.evidence.quote and c.evidence.quote in phrase:
            add(ctx, cond, "hasQuantity", a, b, obj=subj, conf=0.55)
        else:
            add(ctx, subj, "hasCondition", a, b, obj=cond, conf=0.55)


def _condition_rules(ctx: Ctx, seg: Seg):
    cur = [c for c in ctx.cur if c.subject.class_id != CONDITION]
    for m in _THRESH.finditer(seg.text):
        _bind_condition(ctx, cur, seg.text[m.start(): m.end()], seg.start + m.start(), seg.start + m.end())
    if _CAVEAT_LINE.match(seg.text):
        targets = list(ctx.prev)
        targets += [c for c in cur if not c.condition_text]
        lead = len(seg.text) - len(seg.text.lstrip())
        _bind_condition(ctx, targets, seg.text.strip(), seg.start + lead, seg.end)
        return
    m = _CAVEAT_INLINE.search(seg.text)
    if not m or m.start() < 2:
        return
    prefix = seg.text[: m.start()]
    inside = [c for c in cur if c.evidence.quote and c.evidence.quote in prefix and not c.condition_text]
    _bind_condition(ctx, inside, seg.text[m.start():].strip(), seg.start + m.start(), seg.end)


def _process_segment(ctx: Ctx, seg: Seg, *, row_label: str = "", scope: str = ""):
    if len(seg.text.strip()) < 2 or _SKIP.match(seg.text):
        return
    hit = _time_rules(ctx, seg, row_label, scope)
    hit |= _quantity_rules(ctx, seg, row_label, scope)
    hit |= _step_rule(ctx, seg)
    if not hit:
        hit |= _kv_rule(ctx, seg, scope)
    if not hit:
        _field_rule(ctx, seg, row_label, scope)
    _condition_rules(ctx, seg)
    if ctx.cur:
        ctx.prev = ctx.cur
        ctx.cur = []


# ───────── chunk structure ─────────
def _cells(line: str, base: int) -> list[Seg]:
    pipes = [i for i, ch in enumerate(line) if ch == "|"]
    out = []
    for i, p in enumerate(pipes):
        nxt = pipes[i + 1] if i + 1 < len(pipes) else (len(line) if line.rstrip()[-1:] != "|" else None)
        if nxt is not None:
            out.append(Seg(base + p + 1, base + nxt, line[p + 1: nxt]))
    return out


def _subsegs(cell: Seg) -> list[Seg]:
    if "<br>" not in cell.text and "\n" not in cell.text:
        raw = cell.text
        if not raw.strip():
            return []
        lead = len(raw) - len(raw.lstrip())
        trail = len(raw) - len(raw.rstrip())
        return [Seg(cell.start + lead, cell.end - trail, raw.strip())]
    out, pos = [], 0
    for part in re.split(r"<br>|\n", cell.text):
        if part.strip():
            lead = len(part) - len(part.lstrip())
            out.append(Seg(cell.start + pos + lead, cell.start + pos + len(part.rstrip()), part.strip()))
        pos += len(part) + (4 if cell.text[pos + len(part): pos + len(part) + 4] == "<br>" else 1)
    return out


def _is_sep(cells: list[Seg]) -> bool:
    return bool(cells) and all(re.fullmatch(r"\s*:?-{2,}:?\s*", c.text) for c in cells)


def _header_names(rows: list[list[Seg]]) -> list[str]:
    names = []
    n = max(len(r) for r in rows)
    for j in range(n):
        cand = [clean(r[j].text) for r in rows if j < len(r)]
        cand = [c for c in cand if c and not re.fullmatch(r"Col\d+", c)] or [f"Col{j + 1}"]
        names.append(max(cand, key=len))
    return names


def _col_scope(header: str) -> str:
    h = clean(header)
    if not h or h in _LABEL_HEADERS or re.fullmatch(r"Col\d+", h):
        return ""
    return h[:30]


def _process_table(ctx: Ctx, lines: list[tuple[int, str]]):
    rows: list[list[Seg]] = []
    sep_at = None
    for ln_start, ln in lines:
        cs = _cells(ln, ln_start)
        if _is_sep(cs):
            sep_at = len(rows)
            continue
        if cs:
            rows.append(cs)
    doc = ctx.chunk.doc_id
    hdr: list[str] | None = None
    data_from = 0
    if sep_at == 1 and rows:
        hdr = _header_names([rows[0]])
        _HEADER_MEMORY[doc] = hdr
        data_from = 1
    elif rows and doc in _HEADER_MEMORY and len(rows[0]) == len(_HEADER_MEMORY[doc]):
        hdr = _HEADER_MEMORY[doc]
    for r in rows[data_from:]:
        if not r:
            continue
        if len(r) == 1:
            for sg in _subsegs(r[0]):
                _process_segment(ctx, sg)
            continue
        label = " ".join(dict.fromkeys(clean(c.text) for c in r[:1] if clean(c.text)))
        ctx.prev, ctx.cur = [], []
        for sg in _subsegs(r[0]):
            _process_segment(ctx, sg, row_label="")
        for j, cell in enumerate(r[1:], start=1):
            scope = _col_scope(hdr[j]) if hdr and j < len(hdr) else ""
            ctx.prev, ctx.cur = [], []
            for sg in _subsegs(cell):
                _process_segment(ctx, sg, row_label=label, scope=scope)


def _lines(text: str) -> list[tuple[int, str]]:
    lines, pos = [], 0
    for ln in text.split("\n"):
        lines.append((pos, ln))
        pos += len(ln) + 1
    return lines


def extract_by_rules(chunk: Chunk, tbox: TBox | None = None) -> ExtractionResult:
    """Rule extract. ``tbox`` is unused until E7's upper.py publishes class ids."""
    del tbox
    ctx = Ctx(chunk)
    lines = _lines(chunk.text)
    if chunk.kind == "table" or (lines and lines[0][1].lstrip().startswith("|")):
        tbl = [(p, ln) for p, ln in lines if ln.lstrip().startswith("|")]
        other = [(p, ln) for p, ln in lines if not ln.lstrip().startswith("|")]
        if tbl:
            _process_table(ctx, tbl)
        for p, ln in other:
            if not ln.strip():
                ctx.prev = []
                continue
            lead = len(ln) - len(ln.lstrip())
            seg = Seg(p + lead, p + len(ln.rstrip()), ln.strip())
            _process_segment(ctx, seg)
    else:
        for p, ln in lines:
            if not ln.strip():
                ctx.prev = []
                continue
            lead = len(ln) - len(ln.lstrip())
            seg = Seg(p + lead, p + len(ln.rstrip()), ln.strip())
            _process_segment(ctx, seg)
    return ExtractionResult(claims=ctx.claims, part_of=sorted(set(ctx.part_of)))
