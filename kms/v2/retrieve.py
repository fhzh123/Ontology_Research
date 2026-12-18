"""Domain-neutral lexical retrieval. Keep every citation tied to a single source."""
import json
import math
import re
import sqlite3

BUDGET = 4500
_STEP = re.compile(r"(?m)^\s*\((\d{1,3})\)")
_STOP = set("으로 무엇 얼마 어떻게 언제 어떤 있는가 있나요 인가요 가능한가요 알려줘 알려주세요 문서 적힌 얼마이고 없는 있는 대해 경우".split())


def _terms(question):
    words = []
    for word in re.findall(r"[가-힣a-z0-9]+", question.lower()):
        word = re.sub(r"(?<=..)(에서|으로|하는|할|인가요|인가|은|는|이|가|을|를|의|에|로|와|과|도|만|요|까지|부터)$", "", word)
        if len(word) >= 2 and word not in _STOP and word not in words:
            words.append(word)
    return words[:20]


def _rank(conn, terms, question):
    # Short terms cannot use a trigram index. Bound query count independently of k.
    hits = {}
    qualifiers = set(_terms(" ".join(re.findall(r"\(([^()]*)\)", question))))
    for term in terms:
        if len(term) >= 3:
            rows = conn.execute("SELECT chunk_id FROM chunk_fts WHERE chunk_fts MATCH ? "
                                "ORDER BY rank, chunk_id LIMIT 250", (f'"{term}"',)).fetchall()
        else:
            rows = conn.execute("SELECT chunk_id FROM chunk WHERE text LIKE ? "
                                "ORDER BY chunk_id LIMIT 250", (f"%{term}%",)).fetchall()
        weight = math.log1p(250 / (1 + len(rows)))
        if term in qualifiers:
            weight *= 0.35
        for rank, (cid,) in enumerate(rows):
            hits.setdefault(cid, []).append(weight * (1 + 0.25 / (rank + 1)))
    if not hits:
        return {}
    # Prefer concentrated matches over long tables containing incidental mentions.
    marks = ",".join("?" for _ in hits)
    lengths = conn.execute(f"SELECT chunk_id,length(text) FROM chunk WHERE chunk_id IN ({marks})",
                           tuple(hits))
    return {cid: sum(hits[cid]) * math.sqrt(len(hits[cid])) / math.sqrt(1 + length / 95)
            for cid, length in lengths}


def _item(row, score, role, terms):
    cid, doc, page, seq, kind, section, text = row
    context = " › ".join(json.loads(section or "[]")[-2:])[:100]
    # The context label is never included in the verbatim citation.
    prefix = f"[{context}] " if context else ""
    offsets = [text.lower().find(t) for t in terms if t in text.lower()]
    start = max(0, min(min(offsets, default=0) - 60, len(text) - 280))
    return dict(chunk_id=cid, doc_id=doc, page=page, seq=seq, kind=kind,
                section_path=section, text=prefix + text, quote=text[start:start + 280],
                score=score, role=role)


_FIELDS = "chunk_id,doc_id,page,seq,kind,section_path,text"


def _steps(conn, first):
    """Search for successive numbered steps, never arbitrary cross-page neighbors."""
    numbers = _STEP.findall(first[-1])
    if not numbers or numbers[0] != "1":
        return
    expected = int(numbers[-1]) + 1
    for row in conn.execute(f"SELECT {_FIELDS} FROM chunk WHERE doc_id=? AND page BETWEEN ? AND ? "
                            "AND (page,seq)>(?,?) ORDER BY page,seq LIMIT 32",
                            (first[1], first[2], first[2]+2, first[2], first[3])):
        numbers = [int(n) for n in _STEP.findall(row[-1])]
        if not numbers:
            continue
        if numbers != list(range(expected, expected + len(numbers))):
            break
        yield row
        expected += len(numbers)


def retrieve(conn: sqlite3.Connection, question: str, k: int = 8) -> list[dict]:
    """Return up to k ranked hits plus separately citable context, within BUDGET."""
    terms = _terms(question)
    if not terms or k <= 0:
        return []
    scores = _rank(conn, terms, question)
    seeds = sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]
    result = {}
    remaining = BUDGET
    procedure = re.search(r"절차|순서|단계", question)

    def add(row, role):
        nonlocal remaining
        cid = row[0]
        if cid in result:
            return
        item = _item(row, scores.get(cid, 0), role, terms)
        if len(item["text"]) <= remaining:
            result[cid] = item
            remaining -= len(item["text"])

    anchors = []
    for cid in seeds:
        row = conn.execute(f"SELECT {_FIELDS} FROM chunk WHERE chunk_id=?", (cid,)).fetchone()
        if row:
            anchors.append(row)
            add(row, "hit")
    for anchor in anchors:
        if anchor[0] not in result:
            continue
        for row in conn.execute(f"SELECT {_FIELDS} FROM chunk WHERE doc_id=? AND page=? "
                                "AND seq IN (?,?) ORDER BY seq",
                                (anchor[1], anchor[2], anchor[3]-1, anchor[3]+1)):
            add(row, "neighbor")
            if procedure and row[0] in result:
                for step in _steps(conn, row):
                    add(step, "step")
        if procedure:
            for step in _steps(conn, anchor):
                add(step, "step")
    return list(result.values())
