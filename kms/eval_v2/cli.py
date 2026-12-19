"""CLI entrypoint for Study 2 evaluation pipeline (EVAL2).

Owner: Engineer_8 (Carbon).

Usage:
    python -m kms.eval_v2 corpus|generate|qc|run|judge|attribute|tierA|aggregate|report|all [options]

Calls each stage module function explicitly by its exact signature and exits with a
non-zero exit code when a stage is unimplemented or required inputs/targets are missing.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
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


class CliError(SystemExit):
    """Raised when a CLI step fails due to missing input/targets or an unimplemented module."""

    def __init__(self, step: str, message: str, code: int = 1):
        self.step = step
        self.detail = message
        _err(step, message)
        super().__init__(code)


def _log(step: str, msg: str) -> None:
    print(f"\033[36m[eval_v2:{step}]\033[0m {msg}", flush=True)


def _err(step: str, msg: str) -> None:
    print(f"\033[31m[eval_v2:{step}]\033[0m {msg}", file=sys.stderr, flush=True)


def _require_fn(step: str, module_name: str, fn_name: str) -> Callable[..., Any]:
    try:
        mod = importlib.import_module(module_name)
    except ImportError as exc:
        raise CliError(step, f"미구현 ({module_name}.{fn_name}): {exc}", code=2) from exc
    fn = getattr(mod, fn_name, None)
    if not callable(fn):
        raise CliError(step, f"미구현 ({module_name}.{fn_name})", code=2)
    return fn


def _require_file(step: str, path: Path, label: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise CliError(step, f"{label} 파일이 없습니다: {p}", code=1)
    return p


def _dbs_from_args(args: argparse.Namespace) -> dict[str, Path]:
    return {"v1": Path(args.v1_db), "v2": Path(args.v2_db)}


# ───────── Explicit Step Handlers ─────────
def step_corpus(args: argparse.Namespace) -> dict[str, Any]:
    build_raw_corpus = _require_fn("corpus", "kms.eval_v2.corpus", "build_raw_corpus")
    src_db = _require_file("corpus", Path(args.src_db), "원본 KMS DB")
    dst_db = Path(args.corpus)
    res = build_raw_corpus(src_db, dst_db)
    _log("corpus", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_generate(args: argparse.Namespace) -> dict[str, Any]:
    generate = _require_fn("generate", "kms.eval_v2.generate", "generate")
    corpus_path = _require_file("generate", Path(args.corpus), "코퍼스 DB")
    out_path = Path(args.candidates)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = generate(
        corpus_path,
        out_path,
        target=args.target,
        seed=args.seed,
        doc_ids=args.doc_ids,
        max_candidates=args.limit,
    )
    _log("generate", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_qc(args: argparse.Namespace) -> dict[str, Any]:
    run_qc = _require_fn("qc", "kms.eval_v2.qc", "run_qc")
    corpus_path = _require_file("qc", Path(args.corpus), "코퍼스 DB")
    candidates_path = _require_file("qc", Path(args.candidates), "후보 문항(candidates.jsonl)")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = run_qc(corpus_path, candidates_path, out_dir)
    _log("qc", json.dumps(res, ensure_ascii=False, default=str))
    return res


def step_run(args: argparse.Namespace) -> dict[str, str]:
    run_system = _require_fn("run", "kms.eval_v2.systems", "run_system")
    dataset_path = _require_file("run", Path(args.dataset), "데이터셋(eval_dataset_v2.jsonl)")
    out_dir = Path(args.out_dir)
    dbs = _dbs_from_args(args)
    systems = list(args.systems) if args.systems else list(SYSTEMS)
    regimes = list(args.regimes) if args.regimes else list(REGIMES)
    if not systems or not regimes:
        raise CliError("run", "실행할 시스템 또는 체제가 비어 있습니다.", code=1)

    results: dict[str, str] = {}
    for sys_name in systems:
        db_path = dbs["v1"] if sys_name == "v1" else dbs["v2"]
        _require_file("run", db_path, f"{sys_name} 시스템 DB")
        for regime in regimes:
            written = run_system(
                sys_name,
                regime,
                dataset_path,
                out_dir,
                db_path=db_path,
                limit=args.limit,
                resume=not args.no_resume,
            )
            results[f"{sys_name}_{regime}"] = str(written)
    _log("run", json.dumps(results, ensure_ascii=False))
    return results


def step_judge(args: argparse.Namespace) -> dict[str, str]:
    judge_run = _require_fn("judge", "kms.eval_v2.judge", "judge_run")
    dataset_path = _require_file("judge", Path(args.dataset), "데이터셋(eval_dataset_v2.jsonl)")
    out_dir = Path(args.out_dir)
    runs_dir = out_dir / "runs"
    judged_dir = out_dir / "judged"
    corpus_db = Path(args.corpus) if Path(args.corpus).is_file() else None

    if args.run_file is not None:
        run_files = [_require_file("judge", Path(args.run_file), "실행 응답 JSONL")]
    else:
        if args.systems or args.regimes:
            systems = list(args.systems) if args.systems else list(SYSTEMS)
            regimes = list(args.regimes) if args.regimes else list(REGIMES)
            run_files = []
            missing = []
            for s in systems:
                for r in regimes:
                    cand = runs_dir / f"{s}_{r}.jsonl"
                    if cand.is_file():
                        run_files.append(cand)
                    else:
                        missing.append(str(cand))
            if not run_files:
                raise CliError("judge", f"채점할 실행 파일이 없습니다: {missing}", code=1)
        else:
            run_files = sorted(runs_dir.glob("*.jsonl")) if runs_dir.is_dir() else []
            if not run_files:
                raise CliError("judge", f"채점할 실행 파일이 없습니다: {runs_dir}", code=1)

    judged_dir.mkdir(parents=True, exist_ok=True)
    llm_arg = None if args.no_llm_judge else "role"
    results: dict[str, str] = {}
    for rf in run_files:
        out_path = judged_dir / rf.name
        written = judge_run(dataset_path, rf, out_path, corpus_db=corpus_db, llm=llm_arg)
        results[rf.stem] = str(written)
    _log("judge", json.dumps(results, ensure_ascii=False))
    return results


def step_attribute(args: argparse.Namespace) -> str:
    attribute = _require_fn("attribute", "kms.eval_v2.attribute", "attribute")
    out_dir = Path(args.out_dir)
    dataset_path = _require_file("attribute", Path(args.dataset), "데이터셋(eval_dataset_v2.jsonl)")
    judged_dir = out_dir / "judged"
    runs_dir = out_dir / "runs"
    judged_files = sorted(judged_dir.glob("*.jsonl")) if judged_dir.is_dir() else []
    if not judged_files:
        raise CliError("attribute", f"귀속할 채점 파일이 없습니다: {judged_dir}", code=1)

    dbs = {k: p for k, p in _dbs_from_args(args).items() if p.is_file()}
    out_path = out_dir / "attribution.jsonl"
    written = attribute(dataset_path, judged_dir, runs_dir, dbs, out_path=out_path)
    _log("attribute", str(written))
    return str(written)


def step_tier_a(args: argparse.Namespace) -> str:
    build_tier_a = _require_fn("tierA", "kms.eval_v2.quality_v2", "build")
    raw_dbs = _dbs_from_args(args)
    if args.systems:
        target_keys = [s for s in args.systems if s in raw_dbs]
        if not target_keys:
            raise CliError("tierA", f"Tier-A 대상 온톨로지 DB가 없습니다(선택: {args.systems})", code=1)
        dbs = {k: _require_file("tierA", raw_dbs[k], f"{k} 시스템 DB") for k in target_keys}
    else:
        dbs = {k: p for k, p in raw_dbs.items() if p.is_file()}
        if not dbs:
            raise CliError(
                "tierA",
                f"측정할 시스템 DB가 없습니다: v1={raw_dbs['v1']}, v2={raw_dbs['v2']}",
                code=1,
            )

    out_path = Path(args.out_dir) / "gate_tierA.json"
    written = build_tier_a(dbs, out_path)
    _log("tierA", str(written))
    return str(written)


def step_aggregate(args: argparse.Namespace) -> str:
    aggregate = _require_fn("aggregate", "kms.eval_v2.aggregate", "aggregate")
    out_dir = Path(args.out_dir)
    dataset_path = _require_file("aggregate", Path(args.dataset), "데이터셋(eval_dataset_v2.jsonl)")
    judged_dir = out_dir / "judged"
    runs_dir = out_dir / "runs"
    judged_files = sorted(judged_dir.glob("*.jsonl")) if judged_dir.is_dir() else []
    run_files = sorted(runs_dir.glob("*.jsonl")) if runs_dir.is_dir() else []
    if not judged_files and not run_files:
        raise CliError("aggregate", f"집계할 판정/응답 파일이 없습니다: {judged_dir}, {runs_dir}", code=1)

    attribution_path = out_dir / "attribution.jsonl"
    out_path = out_dir / "results.json"
    written = aggregate(
        dataset_path,
        judged_dir,
        runs_dir,
        attribution_path,
        out_path,
        n_boot=args.n_boot,
        seed=args.seed,
    )
    _log("aggregate", str(written))
    return str(written)


def step_report(args: argparse.Namespace) -> list[str]:
    build_all = _require_fn("report", "kms.eval_v2.report", "build_all")
    out_dir = Path(args.out_dir)
    docs_dir = Path(args.docs_dir)
    if not args.demo:
        has_artifacts = any(
            (out_dir / rel).exists()
            for rel in ("results.json", "eval_dataset_v2.jsonl", "dataset_manifest.json", "gate_tierA.json")
        )
        if not has_artifacts:
            raise CliError(
                "report",
                f"리포트 입력 산출물이 없습니다: {out_dir} (데모 데이터로 생성하려면 --demo 지정)",
                code=1,
            )

    paths = build_all(out_dir, docs_dir, demo_mode=True if args.demo else None)
    rendered = [str(p) for p in paths]
    _log("report", json.dumps(rendered, ensure_ascii=False))
    return rendered


def step_all(args: argparse.Namespace) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    ordered: list[tuple[str, Callable[[argparse.Namespace], Any]]] = [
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
        if name == "corpus" and Path(args.corpus).is_file() and not args.rebuild_corpus:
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
    ap.add_argument("step", choices=[*STEPS, "all"], help="Pipeline stage to execute")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Eval2 artifact directory (default: out/eval2)")
    ap.add_argument("--docs-dir", type=Path, default=DEFAULT_DOCS_DIR, help="HTML output directory (default: docs/eval2)")
    ap.add_argument("--src-db", type=Path, default=DEFAULT_V2_DB, help="Source KMS DB for building raw_corpus.db")
    ap.add_argument("--corpus", type=Path, default=None, help="Path to raw_corpus.db (default: <out-dir>/raw_corpus.db)")
    ap.add_argument("--candidates", type=Path, default=None, help="Path to candidates.jsonl (default: <out-dir>/candidates.jsonl)")
    ap.add_argument("--dataset", type=Path, default=None, help="Path to eval_dataset_v2.jsonl (default: <out-dir>/eval_dataset_v2.jsonl)")
    ap.add_argument("--v1-db", type=Path, default=DEFAULT_V1_DB, help="Read-only v1 KMS DB (default: out/v1_full/kms.db)")
    ap.add_argument("--v2-db", type=Path, default=DEFAULT_V2_DB, help="Read-only v2 KMS DB (default: out/v2_full/kms.db)")
    ap.add_argument("--target", type=int, default=None, help="Target dataset item count T (default: corpus formula)")
    ap.add_argument("--seed", type=int, default=0, help="Random seed for deterministic sampling/bootstrap")
    ap.add_argument("--limit", type=int, default=None, help="Optional small-scale trial candidate/question limit")
    ap.add_argument("--doc-ids", nargs="+", default=None, help="Optional doc_id subset for trial candidate generation")
    ap.add_argument("--systems", nargs="+", choices=list(SYSTEMS), default=None, help="Systems to run/judge/tierA (default: v1 v2 rag)")
    ap.add_argument("--regimes", nargs="+", choices=list(REGIMES), default=None, help="Regimes to run/judge (default: offline online)")
    ap.add_argument("--run-file", type=Path, default=None, help="Specific run JSONL file to judge")
    ap.add_argument("--no-resume", action="store_true", help="Re-run from scratch instead of resuming existing run JSONL")
    ap.add_argument("--no-llm-judge", action="store_true", help="Run deterministic L1-only judge without LLM calls")
    ap.add_argument("--n-boot", type=int, default=1000, help="Cluster bootstrap resamples in aggregate (default: 1000)")
    ap.add_argument("--demo", action="store_true", help="Allow report generation with contract-shaped demo data")
    ap.add_argument("--rebuild-corpus", action="store_true", help="Rebuild raw_corpus.db in `all` even if it exists")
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
