"""Entity fact cards + sub-cards, precomputed at build time (V2_PLAN). Owner: Engineer_1 (v2).

Card = markdown rendering of an entity's ACTIVE/CONFLICT claims with scope, condition and a source pointer.
Entities with many claims are split into sub-cards per property so the query path can pull only the relevant ones.
Table `entity_card` is created here (IF NOT EXISTS) so schema.sql stays untouched.

    build_cards(conn, entity_ids=None) -> int       # (re)build; pass ids to refresh only dirty entities
    get_cards(conn, entity_ids, prop_ids=None, max_chars=3000) -> list[dict]
    cards_version(conn) -> str                      # hash of claim state → cache invalidation key
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict

HEAD = "_head"
SPLIT_THRESHOLD = 12        # claims per entity above which sub-cards are split per property
MAX_QUOTE = 70

_DDL = """CREATE TABLE IF NOT EXISTS entity_card (
  entity_id TEXT NOT NULL, sub_key TEXT NOT NULL, title TEXT NOT NULL, body_md TEXT NOT NULL,
  prop_ids TEXT NOT NULL DEFAULT '[]', claim_ids TEXT NOT NULL DEFAULT '[]', n_claims INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (entity_id, sub_key))"""


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL)


def _fmt_value(r: sqlite3.Row, labels: dict[str, str]) -> str:
    if r["object_id"]:
        return labels.get(r["object_id"], r["object_id"])
    v = r["value_text"]
    if v is None and r["value_num"] is not None:
        n = r["value_num"]
        v = str(int(n)) if float(n).is_integer() else str(n)
    v = v or ""
    unit = r["unit"] or ""
    return v if (not unit or v.endswith(unit)) else f"{v}{unit}"


def _line(r: sqlite3.Row, plabel: dict[str, str], elabel: dict[str, str], src: dict[str, tuple]) -> str:
    scope = f" ({r['scope']})" if r["scope"] else ""
    s = f"- [{r['claim_id']}] {plabel.get(r['prop_id'], r['prop_id'])}{scope}: {_fmt_value(r, elabel)}"
    if r["condition_text"]:
        s += f" — 조건: {r['condition_text']}"
    elif r["has_unmodeled_condition"]:
        s += " — 조건 있음(원문 확인)"
    if r["status"] == "CONFLICT":
        s += " ⚠충돌"
    p = src.get(r["claim_id"])
    if p:
        q = p[2].replace("\n", " ")
        s += f"  〔{p[0]} p{p[1]}: \"{q[:MAX_QUOTE]}\"〕"
    return s


def build_cards(conn: sqlite3.Connection, entity_ids: list[str] | None = None) -> int:
    """(Re)build cards. Returns number of card rows written. Entities without ACTIVE/CONFLICT claims get no card."""
    _ensure(conn)
    prev_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        plabel = {r["prop_id"]: r["label_ko"] for r in conn.execute("SELECT prop_id,label_ko FROM onto_property")}
        ents = {r["entity_id"]: r for r in conn.execute("SELECT e.entity_id,e.label,e.class_id,e.description,c.label_ko AS clabel "
                                                         "FROM entity e LEFT JOIN onto_class c USING(class_id)")}
        elabel = {k: v["label"] for k, v in ents.items()}
        aliases: dict[str, list[str]] = defaultdict(list)
        for r in conn.execute("SELECT alias,entity_id FROM entity_alias"):
            if r["alias"] != elabel.get(r["entity_id"]):
                aliases[r["entity_id"]].append(r["alias"])
        src: dict[str, tuple] = {}
        for r in conn.execute("SELECT p.claim_id,p.doc_id,c.page,p.quote FROM claim_provenance p JOIN chunk c USING(chunk_id) "
                              "ORDER BY (p.role='PRIMARY') ASC"):
            src[r["claim_id"]] = (r["doc_id"], r["page"], r["quote"])   # PRIMARY row wins (sorted last)
        where, args = "status IN ('ACTIVE','CONFLICT')", []
        if entity_ids is not None:
            if not entity_ids:
                return 0
            where += f" AND subject_id IN ({','.join('?' * len(entity_ids))})"
            args = list(entity_ids)
            conn.execute(f"DELETE FROM entity_card WHERE entity_id IN ({','.join('?' * len(entity_ids))})", args)
        else:
            conn.execute("DELETE FROM entity_card")
        by_ent: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in conn.execute(f"SELECT * FROM claim WHERE {where} ORDER BY subject_id, prop_id, scope, claim_id", args):
            by_ent[r["subject_id"]].append(r)
        rows = 0
        for eid, claims in by_ent.items():
            e = ents.get(eid)
            if not e:
                continue
            groups: dict[str, list] = defaultdict(list)
            if len(claims) > SPLIT_THRESHOLD:
                for c in claims:
                    groups[c["prop_id"]].append(c)
            else:
                groups["all"] = claims
            head = [f"# {e['label']} ({e['clabel'] or e['class_id']})"]
            if e["description"]:
                head.append(e["description"])
            if aliases.get(eid):
                head.append("별칭: " + ", ".join(sorted(set(aliases[eid]))[:8]))
            n_conf = sum(1 for c in claims if c["status"] == "CONFLICT")
            head.append(f"사실 {len(claims)}건" + (f", 충돌 {n_conf}건" if n_conf else "")
                        + (f" · 세부카드: {', '.join(plabel.get(k, k) for k in groups)}" if len(groups) > 1 else ""))
            conn.execute("INSERT INTO entity_card VALUES (?,?,?,?,?,?,?)",
                         (eid, HEAD, e["label"], "\n".join(head), json.dumps(sorted({c['prop_id'] for c in claims})), "[]", 0))
            rows += 1
            for key, cs in groups.items():
                title = e["label"] if key == "all" else f"{e['label']} · {plabel.get(key, key)}"
                body = f"## {title}\n" + "\n".join(_line(c, plabel, elabel, src) for c in cs)
                conn.execute("INSERT INTO entity_card VALUES (?,?,?,?,?,?,?)",
                             (eid, key, title, body, json.dumps(sorted({c['prop_id'] for c in cs})),
                              json.dumps([c["claim_id"] for c in cs]), len(cs)))
                rows += 1
        conn.commit()
        return rows
    finally:
        conn.row_factory = prev_factory


def get_cards(conn: sqlite3.Connection, entity_ids: list[str], prop_ids: list[str] | None = None, max_chars: int = 3000) -> list[dict]:
    """Head + sub-cards for entities, most relevant first. prop_ids filters sub-cards (None → all); budget in chars."""
    _ensure(conn)
    out, used = [], 0
    want = set(prop_ids or [])
    for eid in entity_ids:
        rows = conn.execute("SELECT sub_key,title,body_md,prop_ids,claim_ids,n_claims FROM entity_card WHERE entity_id=? "
                            "ORDER BY (sub_key!=?) , n_claims", (eid, HEAD)).fetchall()
        for sub, title, body, pids, cids, n in rows:
            if sub != HEAD and want and not (want & set(json.loads(pids))):
                continue
            if used + len(body) > max_chars and out:
                return out
            used += len(body)
            out.append({"entity_id": eid, "sub_key": sub, "title": title, "text": body, "n_claims": n, "claim_ids": json.loads(cids)})
    return out


def cards_version(conn: sqlite3.Connection) -> str:
    h = hashlib.sha1()
    for cid, st in conn.execute("SELECT claim_id,status FROM claim ORDER BY claim_id"):
        h.update(f"{cid}:{st};".encode())
    return h.hexdigest()[:12]
