#!/usr/bin/env python3
"""Reproducible CLI harness for BioTop-Bench (run, select-seeds, diag-standard, verify)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biotopo.benchmarks.evaluator import (  # noqa: E402
    BenchmarkScore,
    evaluate_benchmark_submission,
    select_valid_seeds,
)
from biotopo.benchmarks.leaderboard import (  # noqa: E402
    build_leaderboard,
    build_leaderboard_markdown,
    build_seed_leaderboard,
    build_seed_leaderboard_markdown,
)
from biotopo.benchmarks.signing import (  # noqa: E402
    catalog_sha256,
    engine_version,
    sign_score_record,
)
from biotopo.benchmarks.tasks_catalog import (  # noqa: E402
    TASKS,
    BenchmarkTask,
    generate_task_variant,
    get_task,
    known_solution_seed,
    list_tasks,
)

_VALID_TASK_IDS = {t.id for t in TASKS}


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _parse_task_ids(raw: str) -> List[str]:
    text = (raw or "").strip()
    if not text:
        raise ValueError("--tasks cannot be empty")
    if text.lower() == "all":
        return [t.id for t in list_tasks()]
    out: List[str] = []
    seen = set()
    for part in text.split(","):
        tok = part.strip()
        if not tok:
            raise ValueError(f"Invalid empty entry in --tasks: {raw!r}")
        tid = get_task(tok).id
        if tid not in seen:
            seen.add(tid)
            out.append(tid)
    return out


def _parse_int_csv(raw: str, flag_name: str) -> List[int]:
    text = (raw or "").strip()
    if not text:
        raise ValueError(f"{flag_name} cannot be empty")
    out: List[int] = []
    seen = set()
    for part in text.split(","):
        tok = part.strip()
        if not tok:
            raise ValueError(f"Invalid empty entry in {flag_name}: {raw!r}")
        try:
            val = int(tok)
        except ValueError as exc:
            raise ValueError(f"{flag_name} expects integer values, got {tok!r}") from exc
        if val not in seen:
            seen.add(val)
            out.append(val)
    return out


def _resolve_run_seeds(args: argparse.Namespace) -> Optional[List[int]]:
    if args.no_variant_seed:
        return None
    if args.seeds is not None and args.seeds_file is not None:
        raise ValueError("Cannot specify both --seeds and --seeds-file")
    if args.seeds_file is not None:
        seeds_path = Path(args.seeds_file)
        data = json.loads(seeds_path.read_text(encoding="utf-8"))
        if not isinstance(data, Mapping) or not isinstance(data.get("valid_seeds"), list):
            raise ValueError(f"{seeds_path} must be a JSON object with a 'valid_seeds' list")
        raw_seeds = data["valid_seeds"]
        if not raw_seeds:
            raise ValueError(f"{seeds_path} contains an empty 'valid_seeds' list")
        out: List[int] = []
        for s in raw_seeds:
            if isinstance(s, bool) or not isinstance(s, int):
                raise ValueError(f"Invalid seed in {seeds_path}: {s!r}")
            out.append(int(s))
        return out
    if args.seeds is not None:
        parsed = _parse_int_csv(args.seeds, "--seeds")
        if parsed == [0]:
            return None
        return parsed
    return None


def _load_spec_from_dir(spec_dir: Path, task_id: str) -> Any:
    candidates = [
        spec_dir / f"{task_id}.json",
        spec_dir / f"{task_id}.biotop.json",
        spec_dir / f"{task_id.lower()}.json",
        spec_dir / f"{task_id.lower()}.biotop.json",
    ]
    chosen: Optional[Path] = next((p for p in candidates if p.is_file()), None)
    if chosen is None:
        raise FileNotFoundError(f"No spec file found for {task_id} in {spec_dir}")
    data = json.loads(chosen.read_text(encoding="utf-8"))
    if isinstance(data, Mapping) and isinstance(data.get("spec"), Mapping) and "bounding_box_mm" not in data:
        return dict(data["spec"])
    return data


def _synthesize_offline_spec(task: BenchmarkTask, mesh_quality: str) -> Any:
    from biotopo.ai.router import AIRouter

    base = task.build_spec(mesh_quality=mesh_quality)
    router = AIRouter(REPO_ROOT)
    spec, _used_label, warn = router.generate_spec(
        task.prompt_en,
        provider="heuristic_bionic",
        current_spec=base,
        refine=True,
    )
    if spec is None:
        raise RuntimeError(warn or "offline synthesizer returned None")
    # Preserve the task's immutable boundary conditions so prompt keywords (e.g. substrings)
    # do not trigger false-positive tampering on material/zones/bbox.
    restored = spec.model_copy(deep=True)
    restored.bounding_box_mm = base.bounding_box_mm
    restored.material = base.material
    restored.print_material = base.print_material
    restored.zones = base.zones
    restored.loads = base.loads
    restored.bionic.design_scope = base.bionic.design_scope
    return restored


def _build_submission(
    solver: str,
    task: BenchmarkTask,
    mesh_quality: str,
    spec_dir: Optional[Path],
) -> Any:
    if solver == "known_solution":
        return task.build_spec(known_solution_seed(task.id), mesh_quality=mesh_quality)
    if solver == "offline_synthesizer":
        return _synthesize_offline_spec(task, mesh_quality)
    if solver == "spec_dir":
        if spec_dir is None:
            raise ValueError("--spec-dir is required when --solver=spec_dir")
        return _load_spec_from_dir(spec_dir, task.id)
    raise ValueError(f"Unsupported solver: {solver!r}")


def _fmt_opt(val: Optional[float], digits: int = 2) -> str:
    return "—" if val is None else f"{val:.{digits}f}"


def _fmt_bool(val: Optional[bool]) -> str:
    if val is None:
        return "—"
    return "✓" if val else "✗"


def _evaluate_task_batch(
    task_ids: Sequence[str],
    *,
    solver: str,
    spec_dir: Optional[Path],
    mesh_quality: str,
    run_final_body: bool,
    variant_seed: Optional[int],
    sign: bool,
) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    for tid in task_ids:
        task = get_task(tid) if variant_seed is None else generate_task_variant(tid, variant_seed)
        try:
            sub = _build_submission(solver, task, mesh_quality, spec_dir)
            score_obj = evaluate_benchmark_submission(
                tid,
                sub,
                run_final_body=run_final_body,
                mesh_quality=mesh_quality,
                variant_seed=variant_seed,
            )
            rec = score_obj.to_dict()
        except Exception as exc:
            err_msg = f"solver_error: {type(exc).__name__}: {str(exc)[:220]}"
            print(f"[warn] {tid}: {err_msg}", file=sys.stderr)
            rec = BenchmarkScore(
                task_id=tid,
                rejection_reasons=[err_msg],
                mesh_quality=mesh_quality,
            ).to_dict()
        if sign:
            rec = sign_score_record(rec)
        records[tid] = rec
    return records


def _print_single_run_summary(model_name: str, records: Mapping[str, Mapping[str, Any]]) -> None:
    print(f"\n=== BioTop-Bench Run Summary ({model_name}) ===")
    print("| task_id | pass | score | SF p98/max | wt | time_s | notes |")
    print("|---|---:|---:|---:|---:|---:|---|")
    passed_cnt = 0
    total_score = 0.0
    for tid, rec in records.items():
        ok = bool(rec.get("passed"))
        sc = float(rec.get("score") or 0.0)
        if ok:
            passed_cnt += 1
        total_score += sc
        sf_str = f"{_fmt_opt(rec.get('sf_p98'))}/{_fmt_opt(rec.get('sf_max_excl'))}"
        wt_str = _fmt_bool(rec.get("is_watertight"))
        t_s = float(rec.get("time_s") or 0.0)
        reasons = rec.get("rejection_reasons") or []
        note = str(reasons[0])[:60] if reasons else ""
        print(f"| {tid} | {_fmt_bool(ok)} | {sc:.1f} | {sf_str} | {wt_str} | {t_s:.2f} | {note} |")
    n = max(len(records), 1)
    print(f"\nPassed: {passed_cnt}/{len(records)} | Mean score: {total_score / n:.2f}")


def _print_seed_run_summary(model_name: str, seed_map: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> None:
    print(f"\n=== BioTop-Bench Multi-Seed Summary ({model_name}, K={len(seed_map)}) ===")
    print("| seed | passed | mean_score |")
    print("|---|---:|---:|")
    for seed_label, recs in seed_map.items():
        passed_cnt = sum(1 for r in recs.values() if r.get("passed"))
        mean_sc = sum(float(r.get("score") or 0.0) for r in recs.values()) / max(len(recs), 1)
        print(f"| {seed_label} | {passed_cnt}/{len(recs)} | {mean_sc:.2f} |")


def cmd_run(args: argparse.Namespace) -> int:
    spec_dir: Optional[Path] = None
    if args.solver == "spec_dir":
        if not args.spec_dir:
            print("Error: --spec-dir is required when --solver=spec_dir", file=sys.stderr)
            return 2
        spec_dir = Path(args.spec_dir)
        if not spec_dir.is_dir():
            print(f"Error: --spec-dir does not exist or is not a directory: {spec_dir}", file=sys.stderr)
            return 2

    if args.sign and not os.getenv("BIOTOP_BENCH_HMAC_SECRET", "").strip():
        print("Error: --sign requires BIOTOP_BENCH_HMAC_SECRET to be set", file=sys.stderr)
        return 2

    task_ids = _parse_task_ids(args.tasks)
    seeds = _resolve_run_seeds(args)
    model_name = (args.model_name or args.solver).strip()
    if not model_name:
        print("Error: --model-name cannot be blank", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir) if args.out_dir else (REPO_ROOT / "workspace" / "bench_runs" / _utc_stamp())
    out_dir.mkdir(parents=True, exist_ok=True)
    run_final_body = not args.no_final_body

    if seeds is None:
        task_records = _evaluate_task_batch(
            task_ids,
            solver=args.solver,
            spec_dir=spec_dir,
            mesh_quality=args.quality,
            run_final_body=run_final_body,
            variant_seed=None,
            sign=args.sign,
        )
        results_payload: Dict[str, Any] = {model_name: task_records}
        leaderboard_md = build_leaderboard_markdown(
            results_payload,
            lang="en",
            per_task=True,
            require_signature=args.sign,
        )
        _print_single_run_summary(model_name, task_records)
    else:
        seed_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for sd in seeds:
            seed_map[str(sd)] = _evaluate_task_batch(
                task_ids,
                solver=args.solver,
                spec_dir=spec_dir,
                mesh_quality=args.quality,
                run_final_body=run_final_body,
                variant_seed=sd,
                sign=args.sign,
            )
        results_payload = {model_name: seed_map}
        leaderboard_md = build_seed_leaderboard_markdown(
            results_payload,
            lang="en",
            require_signature=args.sign,
        )
        _print_seed_run_summary(model_name, seed_map)

    results_path = out_dir / "results.json"
    leaderboard_path = out_dir / "leaderboard.md"
    results_path.write_text(json.dumps(results_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    leaderboard_path.write_text(leaderboard_md, encoding="utf-8")
    print(f"Wrote results: {results_path}")
    print(f"Wrote leaderboard: {leaderboard_path}")
    return 0


def cmd_select_seeds(args: argparse.Namespace) -> int:
    task_ids = _parse_task_ids(args.tasks)
    if args.candidates is not None:
        candidates = _parse_int_csv(args.candidates, "--candidates")
    else:
        if args.count < 1:
            print("Error: --count must be >= 1", file=sys.stderr)
            return 2
        candidates = list(range(args.start, args.start + args.count))

    valid_seeds, reports = select_valid_seeds(
        candidates,
        mesh_quality=args.quality,
        task_ids=task_ids,
        return_reports=True,
    )
    payload = {
        "schema": "biotop-bench-seeds/1",
        "engine_version": engine_version(),
        "catalog_sha256": catalog_sha256(),
        "mesh_quality": args.quality,
        "task_ids": task_ids,
        "valid_seeds": valid_seeds,
        "candidate_count": len(candidates),
        "reports": {str(k): v for k, v in reports.items()},
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Selected {len(valid_seeds)}/{len(candidates)} valid seeds: {valid_seeds}")
    print(f"Wrote seeds file: {out_path}")
    return 0


def cmd_diag_standard(args: argparse.Namespace) -> int:
    task_ids = _parse_task_ids(args.tasks)
    lines = [
        "| task_id | draft pass | draft score | draft SF p98/max | draft wt | draft s | standard pass | standard score | standard SF p98/max | standard wt | standard s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for tid in task_ids:
        task = get_task(tid)
        seed = known_solution_seed(tid)
        sc_d = evaluate_benchmark_submission(
            tid,
            task.build_spec(seed, mesh_quality="draft"),
            run_final_body=True,
            mesh_quality="draft",
        )
        sc_s = evaluate_benchmark_submission(
            tid,
            task.build_spec(seed, mesh_quality="standard"),
            run_final_body=True,
            mesh_quality="standard",
        )
        row = [
            tid,
            _fmt_bool(sc_d.passed),
            f"{sc_d.score:.1f}",
            f"{_fmt_opt(sc_d.sf_p98)}/{_fmt_opt(sc_d.sf_max_excl)}",
            _fmt_bool(sc_d.is_watertight),
            f"{sc_d.time_s:.2f}",
            _fmt_bool(sc_s.passed),
            f"{sc_s.score:.1f}",
            f"{_fmt_opt(sc_s.sf_p98)}/{_fmt_opt(sc_s.sf_max_excl)}",
            _fmt_bool(sc_s.is_watertight),
            f"{sc_s.time_s:.2f}",
        ]
        lines.append("| " + " | ".join(row) + " |")
    md_text = "\n".join(lines) + "\n"
    print(md_text, end="")
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md_text, encoding="utf-8")
        print(f"Wrote diagnostic table: {out_path}")
    return 0


def _is_multi_seed_results(data: Mapping[str, Any]) -> bool:
    for model_val in data.values():
        if not isinstance(model_val, Mapping) or not model_val:
            continue
        for key, entry in model_val.items():
            if not isinstance(entry, Mapping):
                continue
            if "score" in entry or "passed" in entry:
                return False
            if str(key).strip().upper() not in _VALID_TASK_IDS:
                return True
            if any(isinstance(sub, Mapping) for sub in entry.values()):
                return True
    return False


def cmd_verify(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    try:
        raw = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Verification failed: unable to read {input_path}: {exc}", file=sys.stderr)
        return 1

    if not isinstance(raw, Mapping) or not raw:
        print(f"Verification failed: {input_path} must contain a non-empty JSON object", file=sys.stderr)
        return 1

    is_multi = _is_multi_seed_results(raw)
    try:
        if is_multi:
            lb = build_seed_leaderboard(
                raw,
                require_signature=True,
                require_same_provenance=args.require_same_provenance,
            )
        else:
            lb = build_leaderboard(
                raw,
                require_signature=True,
                require_same_provenance=args.require_same_provenance,
            )
    except (ValueError, TypeError, KeyError) as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
        return 1

    prov = lb.get("provenance") or {}
    mode_label = "multi-seed" if is_multi else "single-run"
    print(f"Verification OK ({mode_label}, models={len(lb.get('rows', []))})")
    print(f"  verified: {prov.get('signature_verified', False)}")
    print(f"  engine_versions: {prov.get('engine_versions', [])}")
    print(f"  catalog_sha256s: {prov.get('catalog_sha256s', [])}")
    print(f"  comparable: {lb.get('comparable')}")
    print(f"  warnings: {lb.get('warnings', [])}")

    if args.markdown_out:
        if is_multi:
            md = build_seed_leaderboard_markdown(
                raw,
                lang="en",
                require_signature=True,
                require_same_provenance=args.require_same_provenance,
            )
        else:
            md = build_leaderboard_markdown(
                raw,
                lang="en",
                per_task=True,
                require_signature=True,
                require_same_provenance=args.require_same_provenance,
            )
        md_path = Path(args.markdown_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
        print(f"Wrote markdown: {md_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_bench_harness.py",
        description="Reproducible CLI harness for BioTop-Bench evaluation, seed selection, diagnostics, and verification.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. run
    p_run = sub.add_parser("run", help="Evaluate a solver on BioTop-Bench tasks.")
    p_run.add_argument(
        "--solver",
        choices=("known_solution", "offline_synthesizer", "spec_dir"),
        default="known_solution",
        help="Solver mode (default: known_solution).",
    )
    p_run.add_argument(
        "--spec-dir",
        default=None,
        help="Directory with <task_id>.json or <task_id>.biotop.json (required for --solver spec_dir).",
    )
    p_run.add_argument(
        "--model-name",
        default=None,
        help="Model label in results/leaderboard (default: solver name).",
    )
    p_run.add_argument(
        "--tasks",
        default="all",
        help="'all' or comma-separated task IDs like BM-01,TC-01 (default: all).",
    )
    p_run.add_argument(
        "--seeds",
        default=None,
        help="Comma-separated variant seeds (e.g. 101,102). Omit or pass 0 for canonical catalog tasks.",
    )
    p_run.add_argument(
        "--seeds-file",
        default=None,
        help="JSON file containing a 'valid_seeds' list (e.g. from select-seeds).",
    )
    p_run.add_argument(
        "--no-variant-seed",
        action="store_true",
        help="Force canonical catalog tasks (variant_seed=None).",
    )
    p_run.add_argument(
        "--quality",
        choices=("draft", "standard"),
        default="draft",
        help="Mesh quality (default: draft).",
    )
    p_run.add_argument(
        "--no-final-body",
        action="store_true",
        help="Skip final_check FEA during evaluation.",
    )
    p_run.add_argument(
        "--sign",
        action="store_true",
        help="Sign each score record with sign_score_record using BIOTOP_BENCH_HMAC_SECRET.",
    )
    p_run.add_argument(
        "--out-dir",
        default=None,
        help="Output directory (default: workspace/bench_runs/<utc_stamp>).",
    )
    p_run.set_defaults(func=cmd_run)

    # 2. select-seeds
    p_seeds = sub.add_parser("select-seeds", help="Select valid hidden-split seeds using known solutions.")
    p_seeds.add_argument(
        "--candidates",
        default=None,
        help="Comma-separated candidate seed integers (overrides --start/--count).",
    )
    p_seeds.add_argument(
        "--start",
        type=int,
        default=1001,
        help="Starting candidate seed integer when --candidates is omitted (default: 1001).",
    )
    p_seeds.add_argument(
        "--count",
        type=int,
        default=10,
        help="Number of sequential candidate seeds when --candidates is omitted (default: 10).",
    )
    p_seeds.add_argument(
        "--tasks",
        default="all",
        help="'all' or comma-separated task IDs (default: all).",
    )
    p_seeds.add_argument(
        "--quality",
        choices=("draft", "standard"),
        default="draft",
        help="Mesh quality (default: draft).",
    )
    p_seeds.add_argument(
        "--out",
        default=str(REPO_ROOT / "workspace" / "bench_private_seeds.json"),
        help="Output JSON path (default: workspace/bench_private_seeds.json).",
    )
    p_seeds.set_defaults(func=cmd_select_seeds)

    # 3. diag-standard
    p_diag = sub.add_parser("diag-standard", help="Compare known solutions in draft vs standard quality.")
    p_diag.add_argument(
        "--tasks",
        default="BM-01,TC-01,BI-04,DF-01,BA-01",
        help="Comma-separated task IDs (default: BM-01,TC-01,BI-04,DF-01,BA-01).",
    )
    p_diag.add_argument(
        "--out",
        default=None,
        help="Optional Markdown output path.",
    )
    p_diag.set_defaults(func=cmd_diag_standard)

    # 4. verify
    p_verify = sub.add_parser("verify", help="Verify HMAC signatures and provenance of a results.json file.")
    p_verify.add_argument(
        "--input",
        required=True,
        help="Path to results.json.",
    )
    p_verify.add_argument(
        "--require-same-provenance",
        action="store_true",
        help="Fail if results mix different engine_version or catalog_sha256 values.",
    )
    p_verify.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write verified leaderboard Markdown.",
    )
    p_verify.set_defaults(func=cmd_verify)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, KeyError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
