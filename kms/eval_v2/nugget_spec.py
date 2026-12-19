"""Shared nugget decomposition spec: the one rulebook quoted by BOTH the generator prompt
(generate.py) and the verifier prompts (qc.py G1), and used by G1 matching.

Why: in the 20-item trial, 13 of 15 G1 drops were format mismatches, not disagreements about
facts. The generator wrote whole sentences; the verifiers copied raw span text ("체결X",
"20시10분이후"); the two sides also split the answer into different numbers of atoms. Verifiers
stay blind to the generator's nuggets but follow the same decomposition rules, and matching
normalizes typed values instead of comparing strings.

Domain-neutral: no corpus words. Imports nothing from kms.v1/v2 (firewall).
"""
from __future__ import annotations

import re
import unicodedata

SPEC_KO = """[너깃 작성 규칙: 출제자와 검증자 공통]
너깃 = 정답을 구성하는 '원자 사실' 하나. 값(value)은 짧게, 설명 문장은 쓰지 않는다.
1. kind 별 value 형식
   - value : 숫자만(쉼표 제거). 단위는 unit에. 예) value "0.015", unit "%" / value "30", unit "초"
   - time  : HH:MM 24시. 구간이면 "HH:MM-HH:MM". 예) "08:00-08:50"
   - date  : YYYY-MM-DD (연도 모르면 MM-DD)
   - count : 개수 숫자만. unit "개"
   - state : ALLOWED | DISALLOWED | CONFLICT | UNKNOWN 중 하나 (가능/불가 질문)
   - entity: 대상·범주·화면·주체의 이름(명사구, 15자 이내). 예) "관심종목 탭"
   - step  : 절차의 한 단계 이름(명사구, 15자 이내). 순서는 nid 순서로. 예) "주문접수", "시세감시"
   - text  : 위로 표현 불가한 경우만. 25자 이내 핵심구.
2. 원문 표기를 그대로 복사하지 말고 위 형식으로 정규화한다("20시10분이후" -> time "20:10", comparator "ge").
3. 부정은 value에 '불가/X'를 넣지 말고 polarity "neg"로 표시한다("체결X" -> value "체결", polarity "neg").
4. 질문이 직접 묻는 것만 vital=true. 배경·부연·예시는 vital=false 또는 생략.
5. 열거(A5)는 항목마다 너깃 1개 + 총개수 count 1개. 절차(A4)는 단계마다 step 1개.
6. 상충(A7)은 상충하는 두 값을 각각 너깃 1개로(같은 kind), 각자 다른 span에 연결.
7. 근거에 답이 없으면 nuggets=[], state UNKNOWN_ABSTAIN.
"""

_WS = re.compile(r"[\s\u200b]+")
_PUNCT = re.compile(r"[\"'‘’“”「」『』()\[\]{}<>.,;:!?·•~\-_/|*]+")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_TIME = re.compile(r"(\d{1,2})\s*[:시]\s*(\d{2})?")


def _num(s: str) -> str | None:
    m = _NUM.search(str(s).replace(",", ""))
    if not m:
        return None
    v = m.group(0)
    return v.rstrip("0").rstrip(".") if "." in v else v.lstrip("0") or "0"


def _times(s: str) -> list[str]:
    out = []
    for h, mi in _TIME.findall(str(s)):
        out.append(f"{int(h):02d}:{mi or '00'}")
    return out


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"(불가능|불가|x)$", "", _PUNCT.sub("", _WS.sub("", s)))
    return s


def canon(n: dict) -> tuple:
    """Canonical key of a nugget for G1 matching."""
    kind = (n.get("kind") or "text").lower()
    v = n.get("value") or ""
    pol = n.get("polarity") or "pos"
    if kind in ("value", "count"):
        return ("num", _num(v), pol)
    if kind == "time":
        t = _times(v)
        return ("time", "-".join(t) if t else norm_text(v), pol)
    if kind == "state":
        return ("state", str(v).upper(), "pos")
    return ("text", norm_text(v), pol)


def _bigrams(s: str) -> set:
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def same(a: dict, b: dict, text_threshold: float = 0.5) -> bool:
    """Two nuggets express the same atom. Typed kinds: exact after normalization.
    Text kinds (entity/step/text): containment or char-bigram Dice >= threshold."""
    ka, kb = canon(a), canon(b)
    ua, ub = norm_text(a.get("unit") or ""), norm_text(b.get("unit") or "")
    if ua and ub and ua != ub:          # both state a unit: they must agree
        return False
    ca, cb = a.get("comparator"), b.get("comparator")
    if ca and cb and ca != cb and {ca, cb} != {"eq", "range"}:   # null = unspecified
        return False
    if ka[0] != "text" or kb[0] != "text":
        if ka[0] == kb[0]:
            return ka[1] is not None and ka[1:] == kb[1:]
        # value vs text: compare the numbers they carry
        na, nb = _num(a.get("value", "")), _num(b.get("value", ""))
        return na is not None and na == nb and ka[2] == kb[2]
    x, y = ka[1], kb[1]
    if not x or not y or ka[2] != kb[2]:
        return False
    if x in y or y in x:
        return True
    bx, by = _bigrams(x), _bigrams(y)
    return 2 * len(bx & by) / (len(bx) + len(by)) >= text_threshold


def match_vital(reference: list[dict], derived: list[dict]) -> tuple[bool, list]:
    """G1 rule: a one-to-one assignment that covers every VITAL reference nugget.
    Extra derived nuggets (background detail) do not fail the item. Returns (ok, pairs)."""
    vital = [i for i, n in enumerate(reference) if n.get("vital", True)]
    used: set[int] = set()
    pairs = []

    def assign(k: int) -> bool:          # small n; simple backtracking
        if k == len(vital):
            return True
        i = vital[k]
        for j, d in enumerate(derived):
            if j not in used and same(reference[i], d):
                used.add(j); pairs.append((i, j))
                if assign(k + 1):
                    return True
                used.discard(j); pairs.pop()
        return False

    ok = assign(0)
    return ok, (pairs if ok else [])
