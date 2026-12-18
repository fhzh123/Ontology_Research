"""KMS command line. Owner: Manager.

  python -m kms.cli build [--reset] [--no-ocr] [--limit-chunks N]   PDF -> ontology + RDB + TTL + viz
  python -m kms.cli ask "질문"                                       answer with citations
  python -m kms.cli eval                                             golden CQ evaluation
  python -m kms.cli viz                                              rebuild HTML explorer
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .config import get_settings
from .llm import get_llm


def _log(stage: str, msg: str) -> None:
    print(f"\033[36m[{stage}]\033[0m {msg}", flush=True)


def _run_stage(conn, stage: str, fn):
    t0 = time.time()
    cur = conn.execute("INSERT INTO pipeline_run(stage, started_at, status) VALUES (?, datetime('now'), 'RUNNING')", (stage,))
    run_id = cur.lastrowid
    conn.commit()
    try:
        stats = fn() or {}
        conn.execute("UPDATE pipeline_run SET finished_at=datetime('now'), status='OK', stats_json=? WHERE run_id=?",
                     (json.dumps(stats, ensure_ascii=False, default=str), run_id))
        conn.commit()
        _log(stage, f"done in {time.time()-t0:.1f}s {json.dumps(stats, ensure_ascii=False, default=str)[:300]}")
        return stats
    except Exception as e:
        conn.execute("UPDATE pipeline_run SET finished_at=datetime('now'), status='FAILED', stats_json=? WHERE run_id=?",
                     (json.dumps({"error": repr(e)}), run_id))
        conn.commit()
        raise


def cmd_build(args) -> None:
    from .store.db import connect, save_tbox
    from .ingest.pipeline import ingest_all
    from .versions import load
    V = load(args.ver)
    induce_tbox, extract_chunk, canonicalize = V.induce_tbox, V.extract_chunk, V.canonicalize
    from .store.gatekeeper import ingest_claim, ingest_coverage
    from .store.closure import rebuild_closure
    from .store.views import build_semantic_views
    from .models import Chunk, ExtractionResult, ClaimCandidate, EntityRef, Evidence

    s = get_settings()
    s.out_dir.mkdir(parents=True, exist_ok=True)
    _log("config", f"version={args.ver} provider={s.provider} model={s.model} pdf_dir={s.pdf_dir} db={s.db_path}")
    conn = connect(s.db_path, reset=args.reset)

    _run_stage(conn, "1.ingest", lambda: ingest_all(s.pdf_dir, conn, ocr=not args.no_ocr))

    holder = {}

    def _tbox():
        tb = induce_tbox(conn)
        save_tbox(conn, tb)
        holder["tbox"] = tb
        return {"classes": len(tb.classes), "properties": len(tb.properties)}

    _run_stage(conn, "2.tbox", _tbox)

    def _extract():
        rows = conn.execute("SELECT chunk_id, doc_id, page, seq, kind, section_path, text, char_start, char_end, source "
                            "FROM chunk ORDER BY doc_id, page, seq").fetchall()
        if args.limit_chunks:  # trial run: even sample of body chunks across all documents
            body = [r for r in rows if r[4] != "heading"]
            step = max(1, len(body) // args.limit_chunks)
            rows = body[::step][: args.limit_chunks]
        from concurrent.futures import ThreadPoolExecutor

        chunks = [Chunk(chunk_id=r[0], doc_id=r[1], page=r[2], seq=r[3], kind=r[4], section_path=json.loads(r[5] or "[]"),
                        text=r[6], char_start=r[7], char_end=r[8], source=r[9]) for r in rows]
        llm, done = get_llm(), [0]

        def one(ch):
            res = extract_chunk(ch, holder["tbox"])
            done[0] += 1
            if done[0] % 50 == 0:
                _log("3.extract", f"{done[0]}/{len(chunks)} chunks (api calls {llm.calls}, cache hits {llm.cache_hits})")
            return res

        with ThreadPoolExecutor(max_workers=llm.concurrency) as ex:
            results = list(ex.map(one, chunks))  # map keeps chunk order -> deterministic gatekeeper routing
        holder["results"] = results
        return {"chunks": len(rows), "candidates": sum(len(x.claims) for x in results),
                "coverage": sum(len(x.coverage) for x in results)}

    _run_stage(conn, "3.extract", _extract)
    _run_stage(conn, "4.canonicalize", lambda: (holder.__setitem__("results", canonicalize(holder["results"], conn)),
                                                {"unresolved": conn.execute("SELECT count(*) FROM unresolved_alias").fetchone()[0]})[1])

    def _gate():
        routes: dict[str, int] = {}
        for res in holder["results"]:
            for c in res.claims:
                d = ingest_claim(conn, c)
                k = d.route or f"REJECT:{d.rejected_reason}"
                routes[k] = routes.get(k, 0) + 1
            for cov in res.coverage:
                ingest_coverage(conn, cov)
            for child, parent in res.part_of:
                cand = _part_of_claim(conn, child, parent, res)
                if cand:
                    d = ingest_claim(conn, cand)
                    k = d.route or f"REJECT:{d.rejected_reason}"
                    routes[k] = routes.get(k, 0) + 1
        conn.commit()
        return routes

    _run_stage(conn, "5.gatekeeper", _gate)
    _run_stage(conn, "6.closure", lambda: {"closure_rows": rebuild_closure(conn)})
    _run_stage(conn, "7.views", lambda: {"views": build_semantic_views(conn)})
    if args.ver == "v2":
        from .v2.cards import build_cards
        _run_stage(conn, "7b.cards", lambda: {"card_rows": build_cards(conn)})
    _export_all(conn, s)
    llm = get_llm()
    _log("llm", f"real calls={llm.calls} cache hits={llm.cache_hits}")


def _part_of_claim(conn, child: str, parent: str, res):
    """part_of pairs come without evidence; reuse the evidence of a claim mentioning the child."""
    from .models import ClaimCandidate, EntityRef

    ev = next((c.evidence for c in res.claims if c.subject.entity_id == child or (c.object and c.object.entity_id == child)), None)
    if not ev or ":" not in child or ":" not in parent:
        return None
    if not conn.execute("SELECT 1 FROM onto_property WHERE prop_id='partOf'").fetchone():
        return None
    cc, pc = child.split(":", 1)[0], parent.split(":", 1)[0]
    return ClaimCandidate(subject=EntityRef(label=child.split(":", 1)[1], class_id=cc, entity_id=child), prop_id="partOf",
                          object=EntityRef(label=parent.split(":", 1)[1], class_id=pc, entity_id=parent), evidence=ev,
                          confidence=0.6, extractor="part_of")


def _export_all(conn, s) -> None:
    from .ontology.export import export_ttl
    from .ontology.quality import quality_report

    paths = export_ttl(conn, s.out_dir / "ontology")
    _log("8.export", f"{[p.name for p in paths]}")
    q = quality_report(conn)
    (s.out_dir / "quality.json").write_text(json.dumps(q, ensure_ascii=False, indent=2, default=str))
    _log("9.quality", f"saved {s.out_dir / 'quality.json'}")
    cmd_viz(None)


def cmd_viz(_args) -> None:
    s = get_settings()
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from viz.build_viz import build_viz
    except ImportError as e:
        _log("viz", f"skipped ({e})")
        return
    q = _load_json(s.out_dir / "quality.json")
    ev = _load_json(s.out_dir / "eval" / "eval_result.json")
    paths = build_viz(s.db_path, s.out_dir / "viz", quality=q, eval=ev)
    _log("viz", f"{[str(p) for p in paths]}")


def _load_json(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def cmd_ask(args) -> None:
    from .store.db import connect
    from .versions import load

    answer = load(args.ver).answer
    s = get_settings()
    conn = connect(s.db_path)
    a = answer(conn, args.question)
    print(f"\n\033[1m[{a.tier} · {a.status}]\033[0m\n{a.answer}\n")
    for i, c in enumerate(a.citations, 1):
        print(f"  [{i}] {c.doc_title} p.{c.page} — “{c.quote[:120]}”")
    if a.sql:
        print(f"\n  SQL: {a.sql}")


def cmd_eval(_args) -> None:
    from .store.db import connect
    from .eval.run import run_eval
    from .versions import load

    answer = load(_args.ver).answer

    s = get_settings()
    conn = connect(s.db_path)
    res = run_eval(conn, lambda q: answer(conn, q), use_llm=not get_settings().provider == "offline")
    print(json.dumps({k: v for k, v in res.items() if k != "items"}, ensure_ascii=False, indent=2, default=str))
    cmd_viz(None)


def _select_version_outdir(ver: str) -> None:
    """Each version builds into its own out/<ver>/ unless KMS_OUT_DIR is set explicitly."""
    import os

    from .config import REPO_ROOT

    if not (os.environ.get("KMS_OUT_DIR") or "").strip():
        os.environ["KMS_OUT_DIR"] = str(REPO_ROOT / "out" / ver)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="kms")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--reset", action="store_true")
    b.add_argument("--no-ocr", action="store_true")
    b.add_argument("--limit-chunks", type=int, default=0)
    a = sub.add_parser("ask")
    a.add_argument("question")
    sub.add_parser("eval")
    sub.add_parser("viz")
    for sp in sub.choices.values():
        sp.add_argument("--ver", choices=["v1", "v2"], default="v1", help="pipeline version (output: out/<ver>/)")
    args = ap.parse_args(argv)
    _select_version_outdir(args.ver)
    {"build": cmd_build, "ask": cmd_ask, "eval": cmd_eval, "viz": cmd_viz}[args.cmd](args)


if __name__ == "__main__":
    main()
