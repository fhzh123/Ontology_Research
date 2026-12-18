# v2: started as a copy of kms/v1 — being rewritten per TASKS/V2_*.md. Do not import kms.v1 from here.
"""EDC-style canonicalisation: surface-form normalisation → alias dictionary → same-class similarity merge.

Ambiguous near-matches are NOT linked; they are written to `unresolved_alias` (no guessing). Owner: Engineer_1.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from kms.extract.util import entity_id
from kms.models import EntityRef, ExtractionResult

# canonical token -> surface forms (matched after normalisation, longest first, token level inside labels)
ALIASES: dict[str, list[str]] = {
    "KRX": ["한국거래소", "KRX", "krx", "유가증권시장"],
    "NXT": ["넥스트레이드", "NXT", "nxt", "넥스트 레이드"],
    "정규장": ["정규시장", "정규장", "정규 거래시간", "메인마켓"],
    "시간외단일가": ["시간외 단일가", "시간외단일가"],
    "프리마켓": ["프리마켓", "pre-market", "premarket"],
    "애프터마켓": ["애프터마켓", "after-market", "aftermarket"],
    "HTS": ["HTS", "hts", "영웅문4"],
    "MTS": ["MTS", "mts", "영웅문S#", "영웅문SG", "영웅문G"],
    "영업점": ["영업점", "키움금융센터"],
    "간편인증": ["간편인증", "간편 인증"],
    "공동인증서": ["공동인증서", "공동인증", "공인인증서"],
    "지정가": ["지정가", "지정가(보통)", "보통"],
}
# Aliases that only apply when the whole label equals the surface form (avoid corrupting compound labels)
WHOLE_ONLY = {"HTS": ["영웅문4"], "MTS": ["영웅문S#", "영웅문SG", "영웅문G"], "지정가": ["보통", "지정가(보통)"]}


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[★☆*·•▶▷◆◈■□※]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _build_token_map() -> list[tuple[str, str]]:
    pairs = []
    for canon, forms in ALIASES.items():
        for f in forms:
            if f in WHOLE_ONLY.get(canon, []):
                continue
            pairs.append((_plain(f), canon))
    return sorted(pairs, key=lambda p: -len(p[0]))


_TOKENS = _build_token_map()
_WHOLE = {_plain(f).replace(" ", "").lower(): canon for canon, fs in WHOLE_ONLY.items() for f in fs}


def surface_key(label: str) -> tuple[str, str]:
    """(display_label, match_key). display applies alias→canonical token substitution; key ignores space/case/parens-noise."""
    s = _plain(label)
    whole = _WHOLE.get(s.replace(" ", "").lower())
    if whole:
        s = whole
    else:
        for form, canon in _TOKENS:
            pat = re.escape(form)
            if canon.startswith(form) and canon != form:  # '공동인증' must not turn '공동인증서' into '공동인증서서'
                pat += f"(?!{re.escape(canon[len(form):])})"
            s = re.sub(pat, canon, s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -:·,")
    key = re.sub(r"[\s()\[\]{}\-_/.,:;]+", "", s).lower()
    return s, key


def _digits(s: str) -> list[str]:
    return re.findall(r"\d+", s)


def _refs(results: list[ExtractionResult]):
    for r in results:
        for c in r.claims:
            yield c.subject, c.evidence.chunk_id
            if c.object:
                yield c.object, c.evidence.chunk_id
        for cv in r.coverage:
            yield cv.owner, cv.evidence.chunk_id


def canonicalize(results: list[ExtractionResult], conn: sqlite3.Connection) -> list[ExtractionResult]:
    classes = {r[0] for r in conn.execute("SELECT class_id FROM onto_class")}
    # existing entities participate so incremental runs stay consistent
    groups: dict[tuple[str, str], Counter] = defaultdict(Counter)   # (class,key) -> display label counts
    first_chunk: dict[tuple[str, str], str] = {}
    fixed: dict[tuple[str, str], str] = {}                          # (class,key) -> existing entity label
    for cid, label in conn.execute("SELECT class_id, label FROM entity"):
        _disp, key = surface_key(label)
        fixed[(cid, key)] = label
    ref_list = list(_refs(results))
    for ref, chunk_id in ref_list:
        disp, key = surface_key(ref.label)
        if not key:
            continue
        groups[(ref.class_id, key)][disp] += 1
        first_chunk.setdefault((ref.class_id, key), chunk_id)

    # same-class similarity: merge near-identical (typo-level), record merely-similar as unresolved
    merged_into: dict[tuple[str, str], tuple[str, str]] = {}
    unresolved: dict[tuple[str, str], tuple[str, str]] = {}
    by_class: dict[str, list[str]] = defaultdict(list)
    for (cid, key) in list(groups) + [k for k in fixed if k not in groups]:
        if key not in by_class[cid]:
            by_class[cid].append(key)
    for cid, keys in by_class.items():
        keys = sorted(keys, key=lambda k: (-sum(groups[(cid, k)].values()) if (cid, k) in groups else 0, k))
        if len(keys) > 1500:
            continue
        for i, a in enumerate(keys):
            if (cid, a) in merged_into:
                continue
            for b in keys[i + 1:]:
                if (cid, b) in merged_into or (cid, b) not in groups or len(a) < 3 or len(b) < 3:
                    continue
                if _digits(a) != _digits(b):
                    continue
                ratio = SequenceMatcher(None, a, b).ratio()
                if ratio >= 0.92 and abs(len(a) - len(b)) == 1 and (a in b or b in a):  # insertion/deletion only; substitutions (장전/장후) never merge
                    merged_into[(cid, b)] = (cid, a)
                elif ratio >= 0.75 or (a in b or b in a) and min(len(a), len(b)) >= 3:
                    if (cid, b) in groups:
                        unresolved.setdefault((cid, b), (cid, a))

    def root(k):
        while k in merged_into:
            k = merged_into[k]
        return k

    final_label: dict[tuple[str, str], str] = {}
    for gk in groups:
        r = root(gk)
        if r in fixed:
            final_label[gk] = fixed[r]
        else:
            final_label[gk] = max(groups[r].items(), key=lambda kv: (kv[1], -len(kv[0]), kv[0]))[0] if r in groups else groups[gk].most_common(1)[0][0]

    prov_map: dict[str, str] = {}
    entities: dict[str, tuple[str, str]] = {}
    aliases: set[tuple[str, str]] = set()
    for ref, _chunk in ref_list:
        disp, key = surface_key(ref.label)
        gk = (ref.class_id, key)
        if not key or gk not in final_label:
            continue
        canon_label = final_label[gk]
        eid = entity_id(ref.class_id, canon_label)
        ref.canonical_label, ref.entity_id = canon_label, eid
        prov_map[entity_id(ref.class_id, ref.label)] = eid
        entities[eid] = (ref.class_id, canon_label)
        aliases.add((_plain(ref.label), eid))
        aliases.add((disp, eid))
    for r in results:
        r.part_of = sorted({(prov_map.get(c, c), prov_map.get(p, p)) for c, p in r.part_of})

    for eid, (cid, label) in entities.items():
        if cid in classes:
            conn.execute("INSERT OR IGNORE INTO entity(entity_id,label,class_id) VALUES (?,?,?)", (eid, label, cid))
    for alias, eid in aliases:
        if entities[eid][0] in classes and alias:
            conn.execute("INSERT OR IGNORE INTO entity_alias(alias,entity_id) VALUES (?,?)", (alias, eid))
    for (cid, key), (cid2, other) in unresolved.items():
        if (cid, key) in groups and (cid, key) not in merged_into:
            alias = groups[(cid, key)].most_common(1)[0][0]
            note = f"similar to '{final_label.get((cid2, other), other)}' (not merged: below merge threshold)"
            conn.execute("INSERT OR IGNORE INTO unresolved_alias(alias,candidate_class,first_chunk_id,note) VALUES (?,?,?,?)",
                         (alias, cid, first_chunk.get((cid, key)), note))
    conn.commit()
    return results
