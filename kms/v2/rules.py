# v2: started as a copy of kms/v1 — being rewritten per TASKS/V2_*.md. Do not import kms.v1 from here.
"""Rule-based offline extractor over E3 chunks (paragraph lines + Markdown table rows).

Every claim's quote is ONE contiguous slice of ``chunk.text`` (never rebuilt from pieces), so the
gatekeeper's span round-trip check passes by construction. Owner: Engineer_1.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from kms.extract.util import clean, entity_id
from kms.models import Chunk, ClaimCandidate, CoverageCandidate, EntityRef, Evidence, ExtractionResult, TBox

# ───────── vocabularies ─────────
_KRX, _NXT = ("Exchange", "KRX"), ("Exchange", "NXT")
MARKETS: list[tuple[str, tuple[str, str]]] = [
    ("넥스트레이드", _NXT), ("NXT", _NXT), ("한국거래소", _KRX), ("KRX", _KRX),
    ("상해A", ("Market", "상해A")), ("심천A", ("Market", "심천A")), ("상해B", ("Market", "상해B")),
    ("심천B", ("Market", "심천B")), ("동경", ("Market", "일본")), ("미국", ("Market", "미국")),
    ("홍콩", ("Market", "홍콩")), ("중국", ("Market", "중국")), ("일본", ("Market", "일본")),
    ("영국", ("Market", "영국")), ("싱가포르", ("Market", "싱가포르")), ("베트남", ("Market", "베트남")),
]
DOC_MARKET = {"D01": _KRX, "D02": _NXT, "D03": ("Market", "해외주식"), "D04": ("Market", "해외주식"),
              "D05": ("Market", "해외주식"), "D09": ("Market", "해외주식"), "D08": ("Market", "국내주식")}
LABEL_HEADERS = {"구분", "장구분", "장 구분", "항목", "내용", "상세내용", "Col1"}
ORDER_TOKENS = ["조건부지정가", "최유리지정가", "최우선지정가", "스톱지정가", "시장가", "지정가", "중간가", "IOC", "FOK"]
TAX_WORDS = ["증권거래세", "농어촌특별세", "농특세", "인지세", "거래세", "양도소득세", "양도세", "제세금", "세금"]
SKIP_LINE = re.compile(r"^\s*[*※]?\s*(예시|예\)|예를|ex\.|Q\.|A\.)")
TIME_RANGE = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?\s*[~∼～]\s*(익일|다음날)?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d])")
PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
MONEY = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*원")
CCY = re.compile(r"\b(USD|HKD|CNY|JPY)\s*(\d[\d,]*(?:\.\d+)?)")
TPLUS = re.compile(r"T\s*\+\s*(\d)\s*일?")
STEP = re.compile(r"^\s*(?:(\d{1,2})\s*[.)]|([①-⑩]))\s*(\S.*)$")
KV = re.compile(r"^\s*(?:\d+\)\s*|[①-⑩]\s*|[-·•▶▷◆]\s*)?([가-힣A-Za-z()/ ]{2,18}?)\s*[:：]\s*(\S.{1,150})$")
COND = re.compile(r"^\s*(단[,，\s]|\(단|[※*]\s*\S)")
AUTH = {"간편인증": "간편인증", "공동인증서": "공동인증서", "공동인증": "공동인증서"}
CHANNEL = re.compile(r"(HTS|MTS|영업점|영웅문[0-9A-Za-z#]*)")
PROC_SECTION = re.compile(r"(방법|절차|순서|단계|발급|신청|등록|이용|갱신|재발급|로그인)")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"

# the table header of the last table seen per doc → headerless continuation chunks reuse it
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
    coverage: list[CoverageCandidate] = field(default_factory=list)
    part_of: list[tuple[str, str]] = field(default_factory=list)
    seen: set = field(default_factory=set)
    last_label: str | None = None
    prev: list[ClaimCandidate] = field(default_factory=list)
    cur: list[ClaimCandidate] = field(default_factory=list)
    slots: dict = field(default_factory=dict)


# ───────── helpers ─────────
def _market_in(text: str):
    for kw, m in MARKETS:
        if kw in text:
            return m
    return None


def market_for(ctx: Ctx, *texts: str, col_market=None):
    if col_market:
        return col_market
    for t in texts:
        m = t and _market_in(t)
        if m:
            return m
    for s in reversed(ctx.chunk.section_path):
        m = _market_in(s)
        if m:
            return m
    return DOC_MARKET.get(ctx.chunk.doc_id)


def _norm_time(h: str, m: str, s: str | None) -> str:
    return f"{int(h):02d}:{m}" + (f":{s}" if s else "")


def _session_class(label: str) -> str:
    if re.search(r"프리마켓|애프터|시간외|장전|장후", label):
        return "ExtendedHoursSession"
    if re.search(r"동시호가|단일가", label):
        return "AuctionSession"
    if re.search(r"정규|메인|오전장|오후장|실시간", label):
        return "RegularSession"
    return "TradingSession"


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _quote(ctx: Ctx, a: int, b: int) -> str | None:
    q = ctx.chunk.text[a:b].strip()
    return q if q and len(q) <= 400 else None


_FUNCTIONAL = {"startTime", "endTime", "rate", "amount", "limitPct", "marginRate", "thresholdPct", "settlementDays", "stepOrder"}
# (doc_id, subject, prop, scope) -> {chunk_id: value_key}; keeps same-document rows apart so only
# cross-document disagreements reach the gatekeeper as CONFLICT.
_DOC_SLOTS: dict[tuple, dict[str, tuple]] = {}


def _disambiguate(ctx: Ctx, subj, prop: str, scope: str, vkey: tuple) -> str:
    """Within one document, a functional slot may hold only one value; a different value from another
    table row/page means a different slot (qualify scope), never a conflict."""
    base = scope[:30]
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
    if prop in _FUNCTIONAL and obj is None:
        scope = _disambiguate(ctx, subj, prop, scope, (text, num))
    key = (subj, prop, obj, text, num, scope, q)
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


def link(ctx: Ctx, market, prop: str, obj, a: int, b: int):
    if market:
        add(ctx, market, prop, a, b, obj=obj, conf=0.55)


# ───────── segment rules ─────────
def _time_rules(ctx: Ctx, seg: Seg, market, row_label: str, label_start: int | None, scope: str) -> bool:
    hits = list(TIME_RANGE.finditer(seg.text))
    if not hits:
        return False
    scope = scope if "시간" in scope else ""
    done = False
    for m in hits:
        prefix = seg.text[:m.start()] if m is hits[0] else seg.text[hits[hits.index(m) - 1].end():m.start()]
        label = clean(re.sub(r"[(\[]\s*$", "", prefix))
        label = re.sub(r"[\d:~]+$", "", label).strip()
        rest = seg.text[m.end():]
        action = re.search(r"신규|취소|정정|주문|체결|접수|가능|불가", label + " " + rest[:30])
        a0 = seg.start + m.start()
        b0 = seg.start + m.end()
        if label and len(label) > 18:
            label = ""
        if action and not label and ctx.last_label and market:
            # sub-interval of the previous session: keep as description with the interval as scope
            sess = (_session_class(ctx.last_label), f"{market[1]} {ctx.last_label}")
            desc = clean(rest) or clean(prefix)
            if desc:
                add(ctx, sess, "description", seg.start, seg.end, text=desc[:120],
                    scope=f"{_norm_time(m[1], m[2], m[3])}~{_norm_time(m[5], m[6], m[7])}", conf=0.5)
            done = True
            continue
        label = label or row_label or ctx.last_label or clean(ctx.chunk.section_path[-1] if ctx.chunk.section_path else "")[:16]
        if not label or not market:
            continue
        ctx.last_label = label
        sess = (_session_class(label), f"{market[1]} {label}")
        qa = label_start if (label_start is not None and not clean(prefix)) else seg.start
        qa = qa if b0 - qa <= 300 else a0
        start, end = _norm_time(m[1], m[2], m[3]), _norm_time(m[5], m[6], m[7])
        link(ctx, market, "hasSession", sess, qa, b0)
        add(ctx, sess, "startTime", qa, b0, text=start, scope=scope, conf=0.7)
        add(ctx, sess, "endTime", qa, b0, text=end, scope=scope, cond="익일" if m[4] else None, conf=0.7)
        ctx.part_of.append((entity_id(*sess), entity_id(*market)))
        done = True
    return done


def _classify(text: str, is_pct: bool):
    """text → (class_id, prop_id, label) for a numeric token, by domain keywords."""
    if re.search(r"호가단위|틱", text) and not is_pct:
        return "TickSize", "amount", "호가단위"
    if re.search(r"가격제한폭|상한가|하한가|상/하한가|가격변동폭", text) and is_pct:
        return "PriceLimit", "limitPct", "가격제한폭"
    if re.search(r"수수료", text):
        return "Fee", ("rate" if is_pct else "amount"), "수수료"
    for w in TAX_WORDS:
        if w in text:
            return "Tax", ("rate" if is_pct else "amount"), w
    if re.search(r"증거금", text) and is_pct:
        return "Margin", "marginRate", "증거금"
    if re.search(r"거래량", text) and is_pct and re.search(r"이하|이상|유지|한도", text):
        return "Rule", "thresholdPct", "거래량한도"
    return None


_QUAL = ["키워드림", "온라인", "오프라인", "매수", "매도", "최저", "정규장", "시간외", "ETF", "ETN"]
_LINK_PROP = {"TickSize": "hasTickSize", "PriceLimit": "hasPriceLimit", "Fee": "hasCharge", "Tax": "hasCharge",
              "Margin": "hasMargin", "Settlement": "hasSettlement"}


def _numeric_rules(ctx: Ctx, seg: Seg, market, row_label: str, label_start: int | None, hdr: str) -> bool:
    if SKIP_LINE.match(seg.text) or not market:
        return False
    done = False
    t = seg.text
    arrow = max(t.rfind("→"), t.rfind("="))
    toks = []
    for m in PCT.finditer(t):
        toks.append((m.start(), m.end(), "pct", _num(m[1]), "%", m[1]))
    for m in MONEY.finditer(t):
        toks.append((m.start(), m.end(), "won", _num(m[1] + (m[2] or "")), "원", m[1] + (m[2] or "")))
    for m in CCY.finditer(t):
        toks.append((m.start(), m.end(), "ccy", _num(m[2]), m[1], m[2]))
    if not toks:
        # settlement T+N
        pass
    toks.sort()
    if arrow > 0:  # "a → b" / "a = b": keep only the resulting figure
        after = [x for x in toks if x[0] > arrow]
        toks = after[:1] or toks[:0]
    seen_scopes = set()
    for (s0, e0, kind, val, unit, raw) in toks:
        is_pct = kind == "pct"
        window = t[max(0, s0 - 40):e0 + 12]
        cls = _classify(window, is_pct) or (_classify(t, is_pct) if is_pct else None) or _classify(f"{row_label} {hdr}", is_pct)
        if not cls:
            continue
        if cls[0] == "TickSize" and (re.search(r"[=→]", t) or not re.search(r"호가단위", t[max(0, s0 - 14):s0])
                                     and not re.search(r"호가단위", f"{row_label} {hdr}")):
            continue
        if kind == "won" and cls[0] in ("Fee", "Tax", "TickSize") and re.search(r"이상|미만|초과|이내", t[e0:e0 + 6]) \
                and cls[0] != "TickSize":
            continue  # price band bounds, not a charge
        cid, prop, base = cls
        label = f"{market[1]} {base}"
        scope = "/".join(q for q in _QUAL if q in t[max(0, s0 - 30):e0 + 4] or q in row_label)[:30]
        if cid == "TickSize":
            band = re.search(r"([\d,]+원\s*이상(?:\s*[~∼]\s*[\d,]+원\s*미만)?)", t)
            scope = clean(band[1]).replace(" ", "") if band else (clean(row_label) if re.search(r"이상|미만", row_label) else "")
        if (label, prop, scope) in seen_scopes:
            continue
        seen_scopes.add((label, prop, scope))
        a = label_start if (label_start is not None and not re.search(r"[가-힣]", t[:s0])) else seg.start
        a = a if seg.start + e0 - a <= 300 else seg.start + s0
        subj = (cid, label)
        if add(ctx, subj, prop, a, seg.start + e0, text=raw, num=val, unit=unit, scope=scope, conf=0.65):
            if cid in _LINK_PROP:
                link(ctx, market, _LINK_PROP[cid], subj, a, seg.start + e0)
            done = True
    for m in TPLUS.finditer(t):
        if "결제" in t or "결제" in row_label or "결제" in hdr:
            subj = ("Settlement", f"{market[1]} 결제")
            a = label_start if label_start is not None and not re.search(r"[가-힣]", t[:m.start()]) else seg.start
            if add(ctx, subj, "settlementDays", a, seg.start + m.end(), text=m[0], num=float(m[1]), unit="일", conf=0.65):
                link(ctx, market, "hasSettlement", subj, a, seg.start + m.end())
                done = True
            break
    return done


def _order_rules(ctx: Ctx, text_a: int, text_b: int, market, row_label: str, hdr: str) -> bool:
    t = ctx.chunk.text[text_a:text_b]
    if not market or "불가" in t and "가능" not in t:
        return False
    if not re.search(r"호가|주문유형|주문 유형|지정가|시장가", row_label + hdr + t[:80]):
        return False
    found, rest = [], t
    for tok in ORDER_TOKENS:  # longest first; consume so '시장가' does not re-match inside '조건부지정가'
        for _ in re.finditer(re.escape(tok), rest):
            if tok not in found:
                found.append(tok)
        rest = rest.replace(tok, " " * len(tok))
    if "IOC" in found and "시장가" in found:
        found.remove("IOC")
        found[found.index("시장가")] = "시장가"
        found.append("시장가IOC") if "시장가IOC" in t.replace(" ", "") else None
    found = [f for f in found]
    if not found or (len(found) == 1 and not re.search(r"호가유형|주문유형|주문 유형|만\s*가능", row_label + hdr + t)):
        return False
    for tok in found:
        add(ctx, market, "allowsOrderType", text_a, text_b, obj=("OrderType", tok), conf=0.6)
    if re.search(r"만\s*가능", t):
        q = _quote(ctx, text_a, text_b)
        if q:
            ctx.coverage.append(CoverageCandidate(owner=EntityRef(label=market[1], class_id=market[0]),
                                                  prop_id="allowsOrderType", scope="", is_exhaustive=True,
                                                  evidence=Evidence(chunk_id=ctx.chunk.chunk_id, quote=q)))
    return True


def _auth_rules(ctx: Ctx, seg: Seg) -> bool:
    ch = CHANNEL.search(seg.text)
    am = next((v for k, v in AUTH.items() if k in seg.text), None)
    if not (ch and am):
        return False
    chan = ("Channel", ch[1] if not ch[1].startswith("영웅문") else ch[1])
    ok = add(ctx, chan, "requiresAuth", seg.start, seg.end, obj=("AuthMethod", am), conf=0.55)
    add(ctx, ("AuthMethod", am), "availableOn", seg.start, seg.end, obj=chan, conf=0.5)
    return bool(ok)


def _step_rule(ctx: Ctx, seg: Seg) -> bool:
    m = STEP.match(seg.text)
    path = ctx.chunk.section_path
    if not m or not path or not (ctx.chunk.doc_id in ("D06", "D07", "D09", "D10") or PROC_SECTION.search(" ".join(path[-2:]))):
        return False
    if TIME_RANGE.search(seg.text) or len(seg.text) < 6:
        return False
    n = int(m[1]) if m[1] else CIRCLED.index(m[2]) + 1
    plabel = re.sub(r"^(\d+[.)]|[①-⑩])\s*", "", clean(path[-1]))[:30]
    if ctx.chunk.kind == "heading" or clean(seg.text) == clean(path[-1]) or len(clean(m[3])) < 6 or not plabel:
        return False
    proc = ("Procedure", plabel)
    step = ("ProcedureStep", f"{proc[1]} {n}단계")
    add(ctx, proc, "hasStep", seg.start, seg.end, obj=step, conf=0.55)
    if m[1]:  # numeric marker only: the number must literally appear in the quote
        add(ctx, step, "stepOrder", seg.start, seg.end, num=float(n), text=str(n), conf=0.6)
    add(ctx, step, "description", seg.start + m.start(3), seg.end, text=clean(m[3])[:150], conf=0.5)
    ctx.part_of.append((entity_id(*step), entity_id(*proc)))
    return True


def _kv_rule(ctx: Ctx, seg: Seg, market, row_label: str = "") -> bool:
    m = KV.match(seg.text)
    if not m or SKIP_LINE.match(seg.text) or re.search(r"\d:\d", m[1]):
        return False
    key, val = clean(m[1]), clean(m[2])
    if len(key) < 2 or not val or re.fullmatch(r"[\d:~\s]+", val):
        return False
    if market:
        subj = market
    elif ctx.chunk.section_path:
        subj = ("Term", clean(ctx.chunk.section_path[-1])[:30])
    else:
        return False
    return bool(add(ctx, subj, "description", seg.start, seg.end, text=val[:150], scope=key[:30], conf=0.5))


def _process_segment(ctx: Ctx, seg: Seg, *, market, row_label="", label_start=None, hdr="", scope="", cell_mode=False):
    if len(seg.text.strip()) < 3:
        return
    if COND.match(seg.text) and ctx.prev:
        cond = clean(seg.text)[:200]
        for c in ctx.prev:
            if not c.condition_text:
                c.condition_text = cond
    done = _time_rules(ctx, seg, market, row_label, label_start, scope)
    done |= _numeric_rules(ctx, seg, market, row_label, label_start, hdr)
    if not cell_mode:
        done |= _order_rules(ctx, seg.start, seg.end, market, row_label, hdr)
    done |= _auth_rules(ctx, seg)
    done |= _step_rule(ctx, seg)
    if not done:
        _kv_rule(ctx, seg, market, row_label)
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
            out.append(Seg(base + p + 1, base + nxt, line[p + 1:nxt]))
    return out


def _subsegs(cell: Seg) -> list[Seg]:
    out, pos = [], 0
    for part in re.split(r"<br>|\n", cell.text):
        if part.strip():
            lead = len(part) - len(part.lstrip())
            out.append(Seg(cell.start + pos + lead, cell.start + pos + len(part.rstrip()), part.strip()))
        pos += len(part) + (4 if cell.text[pos + len(part):pos + len(part) + 4] == "<br>" else 1)
    return out


def _is_sep(cells: list[Seg]) -> bool:
    return bool(cells) and all(re.fullmatch(r"\s*:?-{2,}:?\s*", c.text) for c in cells)


def _header_names(rows: list[list[Seg]]) -> list[str]:
    names = []
    n = max(len(r) for r in rows)
    for j in range(n):
        cand = [clean(r[j].text) for r in rows if j < len(r)]
        cand = [c for c in cand if c and not re.fullmatch(r"Col\d+", c)] or [f"Col{j + 1}"]
        names.append(max(cand, key=len) if len(cand) > 1 and _market_in(" ".join(cand)) is None else cand[-1] if _market_in(cand[-1]) else cand[0] if len(cand) == 1 else max(cand, key=len))
    return names


def _process_table(ctx: Ctx, lines: list[tuple[int, str]]):
    rows: list[list[Seg]] = []
    sep_at = None
    for ln_start, ln in lines:
        cs = _cells(ln, ln_start)
        if _is_sep(cs):
            sep_at = len(rows)
            continue
        rows.append(cs)
    doc = ctx.chunk.doc_id
    hdr: list[str] | None = None
    data_from = 0
    if sep_at == 1 and rows:
        hrows = [rows[0]]
        if len(rows) > 1 and len(rows[1]) == len(rows[0]) and clean(rows[1][0].text) == clean(rows[0][0].text) and \
                all(len(clean(c.text)) <= 14 and not re.search(r"\d:\d", c.text) for c in rows[1]):
            hrows.append(rows[1])
        hdr = _header_names(hrows)
        _HEADER_MEMORY[doc] = hdr
        data_from = len(hrows)
    elif rows and doc in _HEADER_MEMORY and len(rows[0]) == len(_HEADER_MEMORY[doc]):
        hdr = _HEADER_MEMORY[doc]
    n_label = 1
    if hdr:
        while n_label < len(hdr) - 1 and re.fullmatch(r"Col\d+", hdr[n_label]) and n_label < 2:
            n_label += 1
    for r in rows[data_from:]:
        if len(r) < 2:
            for c in r:
                for sg in _subsegs(c):
                    _process_segment(ctx, sg, market=market_for(ctx, sg.text))
            continue
        lab_cells = r[:n_label]
        labels, seen_l = [], set()
        for c in lab_cells:
            t = clean(c.text)
            if t and t not in seen_l:
                seen_l.add(t)
                labels.append(t)
        row_label = " ".join(labels)
        label_start = lab_cells[0].start if lab_cells else None
        seen_cells: set[str] = set()
        for j in range(n_label, len(r)):
            cell = r[j]
            h = hdr[j] if hdr and j < len(hdr) else ""
            col_market = _market_in(h) if h else None
            scope = "" if col_market or not h or h in LABEL_HEADERS or re.fullmatch(r"Col\d+", h) else h[:30]
            market = market_for(ctx, cell.text, row_label, col_market=col_market)
            ctx.last_label, ctx.prev, ctx.cur = None, [], []
            subs = _subsegs(cell)
            for sg in subs:
                _process_segment(ctx, sg, market=market, row_label=row_label, label_start=label_start, hdr=h, scope=scope)
            body = cell.text.strip()
            if not ctx.prev and body and body not in seen_cells and market and row_label and 2 <= len(body) <= 220:
                # nothing structured found: keep the whole cell as a descriptive claim under the row label
                if not _order_rules(ctx, cell.start, cell.end, market, row_label, h):
                    val = clean(body)
                    if val and not re.fullmatch(r"[-–]+|Col\d+", val):
                        add(ctx, market, "description", cell.start + (len(cell.text) - len(cell.text.lstrip())),
                            cell.end - (len(cell.text) - len(cell.text.rstrip())), text=val[:150], scope=row_label[:30], conf=0.5)
            else:
                _order_rules(ctx, cell.start, cell.end, market, row_label, h)
            seen_cells.add(body)


def extract_by_rules(chunk: Chunk, tbox: TBox | None = None) -> ExtractionResult:
    ctx = Ctx(chunk)
    text = chunk.text
    lines, pos = [], 0
    for ln in text.split("\n"):
        lines.append((pos, ln))
        pos += len(ln) + 1
    if chunk.kind == "table" or (lines and lines[0][1].lstrip().startswith("|")):
        tbl = [(p, l) for p, l in lines if l.lstrip().startswith("|")]
        other = [(p, l) for p, l in lines if not l.lstrip().startswith("|")]
        if tbl:
            _process_table(ctx, tbl)
        for p, l in other:  # continuation fragments of a row cut by the chunk splitter
            for cell in _cells("|" + l + "|", p - 1) if "|" in l else [Seg(p, p + len(l), l)]:
                for sg in _subsegs(cell):
                    _process_segment(ctx, sg, market=market_for(ctx, sg.text))
    else:
        market_ctx = None
        for p, l in lines:
            if not l.strip():
                ctx.last_label = None
                continue
            lead = len(l) - len(l.lstrip())
            sg = Seg(p + lead, p + len(l.rstrip()), l.strip())
            market_ctx = market_for(ctx, sg.text)
            _process_segment(ctx, sg, market=market_ctx)
    return ExtractionResult(claims=ctx.claims, coverage=ctx.coverage, part_of=sorted(set(ctx.part_of)))
