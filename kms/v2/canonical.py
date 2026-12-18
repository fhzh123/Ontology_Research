# v2 (domain-neutral): alias dictionaries live in kms/v2/packs/, none used by default. Do not import kms.v1 from here.
"""EDC-style canonicalisation: surface-form normalisation → alias dictionary → same-class similarity merge.

Ambiguous near-matches are NOT linked; they are written to `unresolved_alias` (no guessing). Owner: Engineer_1.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from kms.v2.packs import Pack, get_pack
from kms.models import EntityRef, ExtractionResult

_DECOR = r"[★☆*·•▶▷◆◈■□●○※]"


def _slug(label: str) -> str:
    s = unicodedata.normalize("NFKC", label).strip().lower()
    s = re.sub(r"[\s/·・]+", "_", s)
    s = re.sub(r"[^0-9a-z가-힣_+\-]", "", s)
    return re.sub(r"_+", "_", s).strip("_") or "x"


def entity_id(class_id: str, label: str) -> str:
    return f"{class_id}:{_slug(label)}"


def _plain(s: str) -> str:
    """Generic normalisation: NFKC (full-width/compat forms), decoration symbols, bracket spacing, whitespace."""
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(_DECOR, "", s)
    s = re.sub(r"\s*([(\[{])\s*", r"\1", s)      # '연차 (유급)' -> '연차(유급)'
    s = re.sub(r"\s*([)\]}])", r"\1", s)
    s = re.sub(r"\)(?=[0-9A-Za-z가-힣])", ") ", s)  # '(유급)휴가' -> '(유급) 휴가'
    return re.sub(r"\s+", " ", s).strip()


class _Norm:
    """Surface-form normaliser; alias substitution comes only from an optional pack."""

    def __init__(self, pack: Pack | None):
        aliases = pack.aliases if pack else {}
        whole_only = pack.whole_only if pack else {}
        pairs = [(_plain(f), canon) for canon, forms in aliases.items() for f in forms if f not in whole_only.get(canon, [])]
        self.tokens = sorted(pairs, key=lambda p: -len(p[0]))
        self.whole = {_plain(f).replace(" ", "").lower(): canon for canon, fs in whole_only.items() for f in fs}

    def surface_key(self, label: str) -> tuple[str, str]:
        """(display_label, match_key). Key ignores space/case/bracket/punctuation noise."""
        s = _plain(label)
        whole = self.whole.get(s.replace(" ", "").lower())
        if whole:
            s = whole
        else:
            for form, canon in self.tokens:
                pat = re.escape(form)
                if canon.startswith(form) and canon != form:  # '공동인증' must not turn '공동인증서' into '공동인증서서'
                    pat += f"(?!{re.escape(canon[len(form):])})"
                s = re.sub(pat, canon, s, flags=re.I)
        s = re.sub(r"\s+", " ", s).strip(" -:·,")
        key = re.sub(r"[\s()\[\]{}\-_/.,:;]+", "", s).lower()
        return s, key


_NORMS: dict[str, _Norm] = {}


def _norm_for(pack: Pack | None) -> _Norm:
    k = pack.name if pack else ""
    if k not in _NORMS:
        _NORMS[k] = _Norm(pack)
    return _NORMS[k]


def surface_key(label: str, pack: Pack | None = None) -> tuple[str, str]:
    return _norm_for(pack).surface_key(label)


_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")
_FAMILIES = ("Quantity", "Schedule")


def _ancestors(conn: sqlite3.Connection, class_id: str | None) -> set[str]:
    out: set[str] = set()
    while class_id and class_id not in out:
        out.add(class_id)
        row = conn.execute("SELECT parent_id FROM onto_class WHERE class_id=?", (class_id,)).fetchone()
        class_id = row[0] if row else None
    return out


def _family(conn: sqlite3.Connection, prop_id: str, obj_class: str) -> str | None:
    """'Quantity' | 'Schedule' | None: by the property's range first, then by the object's class ancestry."""
    row = conn.execute("SELECT kind, range FROM onto_property WHERE prop_id=?", (prop_id,)).fetchone()
    if not row or row[0] != "object":
        return None
    for anc in (_ancestors(conn, row[1]), _ancestors(conn, obj_class)):
        for fam in _FAMILIES:
            if fam in anc:
                return fam
    return None


def _times(*texts: str | None) -> list[str]:
    for t in texts:
        found = [f"{int(h):02d}:{m}" + (f":{sec}" if sec else "") for h, m, sec in _TIME.findall(t or "")]
        if found:
            return found
    return []


def split_object_literals(results: list[ExtractionResult], conn: sqlite3.Connection) -> int:
    """An object-property claim that also carries a literal (value_num/value_text/unit) is split in two:
    (1) the object claim without the literal; (2) data claim(s) on the object entity:
        Quantity family → `value` (+ `unit`); Schedule family → startTime/endTime (clock times) or `duration`.
    Evidence is copied unchanged. Needs entity_ids filled (run after the canonical pass). Returns number of splits."""
    props = {r[0] for r in conn.execute("SELECT prop_id FROM onto_property")}
    n = 0
    for r in results:
        extra: list = []
        for c in r.claims:
            if (c.value_num is None and not c.value_text and not c.unit) or (c.object is not None and not c.object.entity_id):
                continue
            fam = _family(conn, c.prop_id, c.object.class_id if c.object else "")
            if fam is None:
                continue
            if c.object is None:
                # literal sat on an object property with no object: mint the Quantity/Schedule entity from subject + value
                rng = conn.execute("SELECT range FROM onto_property WHERE prop_id=?", (c.prop_id,)).fetchone()[0]
                lit = c.value_text or f"{int(c.value_num) if float(c.value_num).is_integer() else c.value_num}"
                label = _plain(f"{c.subject.label} {lit}{c.unit or ''}" if c.value_text is None else f"{c.subject.label} {lit}")
                if not conn.execute("SELECT 1 FROM onto_class WHERE class_id=?", (rng,)).fetchone():
                    continue
                eid = entity_id(rng, label)
                c.object = EntityRef(label=label, class_id=rng, canonical_label=label, entity_id=eid)
                conn.execute("INSERT OR IGNORE INTO entity(entity_id,label,class_id) VALUES (?,?,?)", (eid, label, rng))
                conn.execute("INSERT OR IGNORE INTO entity_alias(alias,entity_id) VALUES (?,?)", (label, eid))
            quote = c.evidence.quote
            made: list = []

            def data(prop, text=None, num=None, unit=None):
                if prop in props:
                    d = c.model_copy(deep=True)
                    d.subject, d.object = c.object.model_copy(deep=True), None
                    d.prop_id, d.value_text, d.value_num, d.unit, d.scope = prop, text, num, unit, ""
                    made.append(d)

            if fam == "Quantity":
                if c.value_num is not None:
                    data("value", c.value_text or (str(int(c.value_num)) if float(c.value_num).is_integer() else str(c.value_num)), c.value_num, c.unit)
                elif c.value_text:
                    data("value", c.value_text, None, c.unit)
                if c.unit and c.unit in quote and (c.value_num is not None or c.value_text):
                    data("unit", c.unit)
            else:
                ts = _times(c.value_text, quote)
                if len(ts) >= 2:
                    data("startTime", ts[0])
                    data("endTime", ts[1])
                elif c.value_text or c.value_num is not None or c.unit:
                    text = c.value_text or f"{int(c.value_num) if float(c.value_num).is_integer() else c.value_num}{c.unit or ''}"
                    data("duration", text, c.value_num, c.unit)
            if made:
                c.value_text = c.value_num = c.unit = None
                extra.extend(made)
                n += 1
        r.claims.extend(extra)
    return n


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


def canonicalize(results: list[ExtractionResult], conn: sqlite3.Connection, pack: Pack | str | None = None) -> list[ExtractionResult]:
    if isinstance(pack, str) or pack is None:
        pack = get_pack(pack)   # None → env KMS_PACK → no pack (domain-neutral)
    surface_key = _norm_for(pack).surface_key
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
    split_object_literals(results, conn)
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
