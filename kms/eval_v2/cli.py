"""CLI entrypoint for Study 2 evaluation pipeline (EVAL2).

Owner: Engineer_8 (Carbon).

Usage:
    python -m kms.eval_v2 corpus|generate|qc|run|judge|attribute|tierA|aggregate|report|all [options]

Each step delegates strictly to the owning engineer's module function; if a module or
function is not yet implemented, it prints a clear '미구현' message and returns cleanly.
"""
from __future__ import annotations

import argparse
import importlib
import inspect
import json
from pathlib import Path
from typing import Any, Callable

from kms.config import REPO_ROOT

DEFAULT_OUT_DIR = REPO_ROOT / "out" / "eval2"
DEFAULT_DOCS_DIR = REPO_ROOT / "docs" / "eval2"
DEFAULT_V1_DB = REPO_ROOT / "out" / "v1_full" / "kms.db"
DEFAULT_V2_DB = REPO_ROOT / "out" / "v2_full" / "kms.db"
SYSTEMS = ("v1", "v2", "rag")
REGIMES = ("offline", "online")
STEPS = ("corpus", "generate", "qc", "run", "judge", "attribute", "tierA", "aggregate", "report")


def _log(step: str, msg: str) -> None:
    print(f"\033[36m[eval_v2:{step}]\033[0m {msg}", flush=True)


def _resolve_fn(module_name: str, candidates: tuple[str, ...]) -> Callable[..., Any] | None:
    try:
        mod = importlib.import_module(module_name)
    except ImportError:
        return None
    for name in candidates:
        fn = getattr(mod, name, None)
        if callable(fn):
            return fn
    return None


def _not_implemented(step: str, module_name: str, fn_names: tuple[str, ...]) -> dict[str, Any]:
    msg = f"미구현 ({module_name}.{fn_names[0]})"
    _log(step, msg)
    return {"step": step, "status": "not_implemented", "message": msg}


def _call_flexible(fn: Callable[..., Any], positional: list[Any], keyword_pool: dict[str, Any]) -> Any:
    """Invoke `fn` adapting keyword arguments to its declared signature."""
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)

    # Filter keyword_pool to accepted parameter names (excluding ones already covered by positional args)
    pos_names = {
        p.name
        for p in params[: len(positional)]
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    }
    kw: dict[str, Any] = {}
    for k, v in keyword_pool.items():
        if v is None:
            continue
        if k in pos_names:
            continue
        if accepts_var_kw or any(p.name == k for p in params):
            kw[k] = v
    return fn(*positional, **kw)


def _dbs_from_args(args: argparse.Namespace) -> dict[str, Path]:
    dbs: dict[str, Path] = {}
    for key, p in (("v1", Path(args.v1_db)), ("v2", Path(args.v2_db))):
        dbs[key] = p
    return dbs


# ───────── Steps ─────────
def step_corpus(args: argparse.Namespace) -> Any:
    from .corpus import build_raw_corpus

    src_db = Path(args.src_db)
    dst_db = Path(args.corpus)
    res = build_raw_corpus(src_db, dst_db)
    _log("corpus", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_generate(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.generate", ("generate",))
    if fn is None:
        return _not_implemented("generate", "kms.eval_v2.generate", ("generate",))
    out_path = Path(args.candidates)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = _call_flexible(
        fn,
        [Path(args.corpus), out_path],
        {"target": args.target, "seed": args.seed, "limit": args.limit},
    )
    _log("generate", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_qc(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.qc", ("run_qc", "qc"))
    if fn is None:
        return _not_implemented("qc", "kms.eval_v2.qc", ("run_qc",))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = _call_flexible(
        fn,
        [Path(args.corpus), Path(args.candidates), out_dir],
        {"target": args.target, "seed": args.seed, "limit": args.limit},
    )
    _log("qc", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_run(args: argparse.Namespace) -> Any:
    fn = _resolve_fn(
        "kms.eval_v2.systems",
        ("run_all", "run_systems", "run_system", "run"),
    )
    if fn is None:
        return _not_implemented("run", "kms.eval_v2.systems", ("run_all", "run_system", "run"))

    dataset_path = Path(args.dataset)
    out_dir = Path(args.out_dir)
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    dbs = _dbs_from_args(args)
    systems = list(args.systems) if args.systems else list(SYSTEMS)
    regimes = list(args.regimes) if args.regimes else list(REGIMES)

    sig = inspect.signature(fn)
    param_names = [p.name for p in sig.parameters.values()]

    # Single-system runner signature: e.g. run_system(system, regime, dataset_path, ...) or (dataset_path, system, regime, ...)
    if "system" in param_names and "systems" not in param_names:
        results = {}
        for sys_name in systems:
            for reg in regimes:
                run_out = runs_dir / f"{sys_name}_{reg}.jsonl"
                db_path = dbs.get("v1") if sys_name == "v1" else dbs.get("v2")
                kw_pool = {
                    "dataset_path": dataset_path,
                    "dataset": dataset_path,
                    "system": sys_name,
                    "regime": reg,
                    "out_path": run_out,
                    "out_dir": out_dir,
                    "runs_dir": runs_dir,
                    "db_path": db_path,
                    "dbs": dbs,
                    "limit": args.limit,
                }
                # Build positional arguments in declared parameter order for required params
                pos_args = []
                for p in sig.parameters.values():
                    if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                        break
                    if p.name in kw_pool:
                        pos_args.append(kw_pool[p.name])
                    elif p.default is not inspect.Parameter.empty:
                        break
                results[f"{sys_name}_{reg}"] = _call_flexible(fn, pos_args, kw_pool)
        _log("run", json.dumps(results, ensure_ascii=False, default=str))
        return results

    # Batch runner signature
    kw_pool = {
        "dataset_path": dataset_path,
        "dataset": dataset_path,
        "out_dir": out_dir,
        "runs_dir": runs_dir,
        "dbs": dbs,
        "systems": systems,
        "regimes": regimes,
        "limit": args.limit,
    }
    pos_args = []
    for p in sig.parameters.values():
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            break
        if p.name in kw_pool:
            pos_args.append(kw_pool[p.name])
        elif p.default is not inspect.Parameter.empty:
            break
    res = _call_flexible(fn, pos_args, kw_pool)
    _log("run", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_judge(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.judge", ("judge_run", "judge_all", "judge"))
    if fn is None:
        return _not_implemented("judge", "kms.eval_v2.judge", ("judge_run",))

    dataset_path = Path(args.dataset)
    out_dir = Path(args.out_dir)
    runs_dir = out_dir / "runs"
    judged_dir = out_dir / "judged"
    judged_dir.mkdir(parents=True, exist_ok=True)

    if args.run_file:
        run_files = [Path(args.run_file)]
    else:
        systems = list(args.systems) if args.systems else list(SYSTEMS)
        regimes = list(args.regimes) if args.regimes else list(REGIMES)
        run_files = [
            runs_dir / f"{s}_{r}.jsonl"
            for s in systems
            for r in regimes
            if (runs_dir / f"{s}_{r}.jsonl").exists()
        ]
        if not run_files and runs_dir.exists():
            run_files = sorted(runs_dir.glob("*.jsonl"))

    if not run_files:
        msg = f"채점할 실행 파일이 없습니다: {runs_dir}"
        _log("judge", msg)
        return {"step": "judge", "status": "skipped", "message": msg}

    results = {}
    for rf in run_files:
        out_path = judged_dir / rf.name
        results[rf.stem] = _call_flexible(
            fn,
            [dataset_path, rf, out_path],
            {"corpus_path": Path(args.corpus), "dbs": _dbs_from_args(args)},
        )
    _log("judge", json.dumps(results, ensure_ascii=False, default=str))
    return results


def step_attribute(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.attribute", ("attribute", "run_attribute"))
    if fn is None:
        return _not_implemented("attribute", "kms.eval_v2.attribute", ("attribute",))

    out_dir = Path(args.out_dir)
    dataset_path = Path(args.dataset)
    judged_dir = out_dir / "judged"
    runs_dir = out_dir / "runs"
    out_path = out_dir / "attribution.jsonl"
    dbs = _dbs_from_args(args)
    res = _call_flexible(
        fn,
        [dataset_path, judged_dir, runs_dir, dbs],
        {"out_path": out_path, "out_dir": out_dir},
    )
    _log("attribute", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_tier_a(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.quality_v2", ("build", "run_tier_a", "evaluate"))
    if fn is None:
        return _not_implemented("tierA", "kms.eval_v2.quality_v2", ("build",))

    out_path = Path(args.out_dir) / "gate_tierA.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dbs = _dbs_from_args(args)
    res = _call_flexible(fn, [dbs, out_path], {})
    _log("tierA", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_aggregate(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.aggregate", ("aggregate", "build", "run_aggregate"))
    if fn is None:
        return _not_implemented("aggregate", "kms.eval_v2.aggregate", ("aggregate", "build"))

    out_dir = Path(args.out_dir)
    dataset_path = Path(args.dataset)
    judged_dir = out_dir / "judged"
    runs_dir = out_dir / "runs"
    attribution_path = out_dir / "attribution.jsonl"
    tier_a_path = out_dir / "gate_tierA.json"
    out_path = out_dir / "results.json"

    sig = inspect.signature(fn)
    kw_pool = {
        "out_dir": out_dir,
        "dataset_path": dataset_path,
        "dataset": dataset_path,
        "judged_dir": judged_dir,
        "runs_dir": runs_dir,
        "attribution_path": attribution_path,
        "attribution": attribution_path,
        "tier_a_path": tier_a_path,
        "gate_path": tier_a_path,
        "out_path": out_path,
    }
    pos_args = []
    for p in sig.parameters.values():
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            break
        if p.name in kw_pool:
            pos_args.append(kw_pool[p.name])
        elif p.default is not inspect.Parameter.empty:
            break
    res = _call_flexible(fn, pos_args, kw_pool)
    _log("aggregate", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_report(args: argparse.Namespace) -> Any:
    fn = _resolve_fn("kms.eval_v2.report", ("build_reports", "build_report", "build", "generate_reports", "render_all"))
    if fn is None:
        return _not_implemented("report", "kms.eval_v2.report", ("build", "build_reports"))

    out_dir = Path(args.out_dir)
    docs_dir = Path(args.docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)

    sig = inspect.signature(fn)
    kw_pool = {
        "eval_dir": out_dir,
        "data_dir": out_dir,
        "in_dir": out_dir,
        "src_dir": out_dir,
        "out_dir": docs_dir,
        "docs_dir": docs_dir,
        "html_dir": docs_dir,
    }
    params = [
        p
        for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(params) >= 2:
        pos_args = [out_dir, docs_dir]
    elif len(params) == 1:
        pos_args = [docs_dir if "doc" in params[0].name or "html" in params[0].name else out_dir]
    else:
        pos_args = []
    res = _call_flexible(fn, pos_args, kw_pool)
    _log("report", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_all(args: argparse.Namespace) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    ordered = [
        ("corpus", step_corpus),
        ("generate", step_generate),
        ("qc", step_qc),
        ("run", step_run),
        ("judge", step_judge),
        ("attribute", step_attribute),
        ("tierA", step_tier_a),
        ("aggregate", step_aggregate),
        ("report", step_report),
    ]
    for name, handler in ordered:
        if name == "corpus" and Path(args.corpus).exists() and not args.rebuild_corpus:
            _log("corpus", f"기존 코퍼스 유지: {args.corpus}")
            summary[name] = {"status": "exists", "path": str(args.corpus)}
            continue
        summary[name] = handler(args)
    return summary


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m kms.eval_v2",
        description="Study 2 ontology evaluation dataset & assessment pipeline (EVAL2)",
    )
    ap.add_argument(
        "step",
        choices=[*STEPS, "all"],
        help="Pipeline stage to execute",
    )
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Eval2 artifact directory (default: out/eval2)")
    ap.add_argument("--docs-dir", type=Path, default=DEFAULT_DOCS_DIR, help="HTML output directory (default: docs/eval2)")
    ap.add_argument("--src-db", type=Path, default=DEFAULT_V2_DB, help="Source KMS DB for building raw_corpus.db")
    ap.add_argument("--corpus", type=Path, default=None, help="Path to raw_corpus.db (default: <out-dir>/raw_corpus.db)")
    ap.add_argument("--candidates", type=Path, default=None, help="Path to candidates.jsonl (default: <out-dir>/candidates.jsonl)")
    ap.add_argument("--dataset", type=Path, default=None, help="Path to eval_dataset_v2.jsonl (default: <out-dir>/eval_dataset_v2.jsonl)")
    ap.add_argument("--v1-db", type=Path, default=DEFAULT_V1_DB, help="Read-only v1 KMS DB (default: out/v1_full/kms.db)")
    ap.add_argument("--v2-db", type=Path, default=DEFAULT_V2_DB, help="Read-only v2 KMS DB (default: out/v2_full/kms.db)")
    ap.add_argument("--target", type=int, default=None, help="Target dataset item count T (default: corpus formula)")
    ap.add_argument("--seed", type=int, default=0, help="Random seed for deterministic sampling")
    ap.add_argument("--limit", type=int, default=None, help="Optional small-scale trial item limit")
    ap.add_argument("--systems", nargs="+", choices=list(SYSTEMS), default=None, help="Systems to run/judge (default: v1 v2 rag)")
    ap.add_argument("--regimes", nargs="+", choices=list(REGIMES), default=None, help="Regimes to run/judge (default: offline online)")
    ap.add_argument("--run-file", type=Path, default=None, help="Specific run JSONL file to judge")
    ap.add_argument("--rebuild-corpus", action="store_true", help="Rebuild raw_corpus.db in `all` even if it already exists")
    return ap


def main(argv: list[str] | None = None) -> Any:
    ap = build_parser()
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    if args.corpus is None:
        args.corpus = out_dir / "raw_corpus.db"
    if args.candidates is None:
        args.candidates = out_dir / "candidates.jsonl"
    if args.dataset is None:
        args.dataset = out_dir / "eval_dataset_v2.jsonl"

    dispatch: dict[str, Callable[[argparse.Namespace], Any]] = {
        "corpus": step_corpus,
        "generate": step_generate,
        "qc": step_qc,
        "run": step_run,
        "judge": step_judge,
        "attribute": step_attribute,
        "tierA": step_tier_a,
        "aggregate": step_aggregate,
        "report": step_report,
        "all": step_all,
    }
    return dispatch[args.step](args)


if __name__ == "__main__":  # pragma: no cover
    main()
