"""Command line: ``python -m evals run|list|summarize|compare``."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evals.definitions import CATEGORIES, Case, load_cases, load_smoke_ids

RESULTS_DIR = Path(__file__).parent / "results"

_REGRADE_HELP = "Grade the recorded attempts again with the current graders (attempts.jsonl is not changed)."

EVAL_DEPLOYMENT_ENV = {
    "ODESSY_DEPLOYMENT": "split",
    "ODESSY_LOCAL_OS": "linux",
    "ODESSY_LAPTOP_OS": "windows",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Odessy agent evaluation suite.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="Run the cases against one model configuration.")
    run.add_argument(
        "--backend",
        required=True,
        help="Model backend, as for `python -m odessy --model-backend`: auto, lfm, ollama, claude, openai, deepseek, qwen, kimi, custom.",
    )
    run.add_argument("--repeat", type=int, default=3, help="Attempts per case (default 3).")
    run.add_argument(
        "--attempt-timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help=(
            "Backstop for awaitable work in one attempt (default 1800; 0 disables). "
            "Cannot interrupt synchronous inference; local streams have a separate budget."
        ),
    )
    run.add_argument(
        "--max-model-calls",
        type=int,
        default=None,
        help="Model calls allowed per turn, as ODESSY_MAX_MODEL_CALLS in the CLI "
        "(default: the CLI's default, 8 for cloud backends and 4 for local ones).",
    )
    run.add_argument(
        "--max-infra-errors",
        type=int,
        default=5,
        help="Stop the run after this many infrastructure errors in a row (default 5; 0 never stops).",
    )
    run.add_argument(
        "--concurrency",
        type=int,
        default=1,
        metavar="N",
        help=(
            "Attempts to run in parallel (default 1, serial). Each worker builds its own "
            "model, because a cloud adapter keeps the messages of the turn it is running. "
            "With N > 1 the infrastructure-error streak is counted in completion order and "
            "in-flight attempts finish before the run stops."
        ),
    )
    run.add_argument("--category", action="append", choices=CATEGORIES, help="Only these categories (repeatable).")
    run.add_argument("--case", action="append", dest="case_ids", help="Only these case ids (repeatable).")
    run.add_argument("--label", help="Name for this run in reports (default: the backend).")
    run.add_argument("--output-dir", type=Path, help="Where to write results (default: evals/results/<time>-<label>).")
    run.add_argument(
        "--smoke",
        action="store_true",
        help="Run the ids in evals/smoke.txt (one repeat is the cheap way to use this).",
    )
    run.add_argument(
        "--mode",
        choices=("voice", "text"),
        default="voice",
        help="Which call ceiling to use when --max-model-calls is omitted. "
        "voice keeps the spoken cloud default of 8. text uses the typed cloud default of 20.",
    )

    listing = commands.add_parser("list", help="List the cases.")
    listing.add_argument("--smoke", action="store_true", help="List only the ids in evals/smoke.txt.")
    listing.add_argument("--summary", action="store_true", help="Show case counts by category instead of prompts.")

    summarize = commands.add_parser("summarize", help="Regenerate summary.md/json for a run directory.")
    summarize.add_argument("run_dir", type=Path)
    summarize.add_argument("--regrade", action="store_true", help=_REGRADE_HELP)

    compare = commands.add_parser("compare", help="Compare several run directories side by side.")
    compare.add_argument("run_dirs", type=Path, nargs="+")
    compare.add_argument("--output", type=Path, help="Write the comparison here as well as printing it.")
    compare.add_argument("--regrade", action="store_true", help=_REGRADE_HELP)

    baseline = commands.add_parser("baseline", help="Record a finished run as a named baseline.")
    baseline.add_argument("run_dir", type=Path)
    baseline.add_argument("--name", required=True, help="Baseline name; stored as evals/baselines/<name>.json.")
    baseline.add_argument("--force", action="store_true", help="Replace an existing baseline of that name.")

    gate = commands.add_parser("gate", help="Compare a run against a stored baseline.")
    gate.add_argument("run_dir", type=Path)
    gate.add_argument("--baseline", help="Baseline name, as stored in evals/baselines/<name>.json.")
    gate.add_argument("--baseline-file", type=Path, help="Read the baseline from this path instead.")
    gate.add_argument(
        "--tolerance",
        type=float,
        default=None,
        metavar="FRACTION",
        help="Allowed drop per category, as a fraction (default 0.05, five points).",
    )
    gate.add_argument(
        "--strict-cases",
        action="store_true",
        help="Fail when a case that always passed now always fails (default: report it).",
    )
    gate.add_argument(
        "--allow-case-change",
        action="store_true",
        help="Compare anyway when the case list changed. Rates are then over different cases.",
    )
    gate.add_argument(
        "--allow-model-change",
        action="store_true",
        help="Compare anyway when the model, backend or turn mode changed.",
    )
    gate.add_argument("--json", action="store_true", help="Print the result as JSON.")

    args = parser.parse_args(argv)
    if args.command == "baseline":
        return _write_baseline(args)
    if args.command == "gate":
        return _gate(args)
    if args.command == "list":
        return _list(smoke=args.smoke, summary=args.summary)
    if args.command == "summarize":
        from evals.report import write_summary

        write_summary(args.run_dir, regrade_records=args.regrade)
        print((args.run_dir / "summary.md").read_text(encoding="utf-8"))
        return 0
    if args.command == "compare":
        return _compare(args.run_dirs, args.output, regrade=args.regrade)
    return asyncio.run(_run(args))


def _list(*, smoke: bool = False, summary: bool = False) -> int:
    cases = load_cases()
    if smoke:
        cases = _select(cases, None, load_smoke_ids())
    if summary:
        counts = Counter(case.category for case in cases)
        for category in sorted(counts):
            print(f"{category}: {counts[category]}")
    else:
        width = max((len(case.id) for case in cases), default=36)
        for case in cases:
            print(f"{case.category:14s} {case.id:{width}s}  {case.prompt}")
    print(f"{len(cases)} cases")
    return 0


def _compare(run_dirs: list[Path], output: Path | None, *, regrade: bool = False) -> int:
    from evals.report import render_comparison, write_summary

    runs = []
    for run_dir in run_dirs:
        summary = write_summary(run_dir, regrade_records=regrade)
        metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
        runs.append((metadata.get("label", run_dir.name), summary))
    text = render_comparison(runs)
    print(text)
    if output is not None:
        output.write_text(text, encoding="utf-8")
    return 0


def _write_baseline(args: argparse.Namespace) -> int:
    from evals.gate import BASELINES, NotComparable, baseline_payload
    from evals.report import write_summary

    if not (args.run_dir / "attempts.jsonl").exists():
        raise SystemExit(f"no attempts.jsonl in {args.run_dir}")
    summary = write_summary(args.run_dir)
    metadata = json.loads((args.run_dir / "metadata.json").read_text(encoding="utf-8"))
    try:
        payload = baseline_payload(args.name, summary, metadata)
    except NotComparable as exc:
        raise SystemExit(str(exc)) from exc
    path = BASELINES / f"{args.name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not args.force:
        raise SystemExit(f"baseline {args.name!r} already exists; pass --force to replace it")
    path.write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Recorded {path} ({summary.get('attempts')} attempts, pass rate {summary.get('pass_rate')})")
    return 0


def _gate(args: argparse.Namespace) -> int:
    from evals.gate import DEFAULT_TOLERANCE, NotComparable, compare, load_baseline, render
    from evals.report import write_summary

    if bool(args.baseline) == bool(args.baseline_file):
        raise SystemExit("choose one baseline: --baseline NAME or --baseline-file PATH")
    tolerance = DEFAULT_TOLERANCE if args.tolerance is None else args.tolerance
    if not 0 <= tolerance <= 1:
        raise SystemExit("--tolerance is a fraction between 0 and 1")

    summary = write_summary(args.run_dir)
    metadata = json.loads((args.run_dir / "metadata.json").read_text(encoding="utf-8"))
    if args.baseline_file is not None:
        baseline = json.loads(args.baseline_file.read_text(encoding="utf-8"))
    else:
        try:
            baseline = load_baseline(args.baseline)
        except FileNotFoundError as exc:
            raise SystemExit(str(exc)) from exc

    try:
        result = compare(
            summary, metadata, baseline,
            tolerance=tolerance,
            strict_cases=args.strict_cases,
            allow_case_change=args.allow_case_change,
            allow_model_change=args.allow_model_change,
        )
    except NotComparable as exc:
        print(f"NOT COMPARABLE: {exc}")
        return 2

    print(json.dumps(result, indent=2) if args.json else render(result, baseline))
    return 0 if result["status"] == "pass" else 1


def _select(cases: list[Case], categories: list[str] | None, case_ids: list[str] | None) -> list[Case]:
    if case_ids:
        unknown = set(case_ids) - {case.id for case in cases}
        if unknown:
            raise SystemExit(f"unknown case ids: {sorted(unknown)}")
        cases = [case for case in cases if case.id in case_ids]
    if categories:
        cases = [case for case in cases if case.category in categories]
    return cases


async def _run(args: argparse.Namespace) -> int:
    # Imported here so `list`/`compare` work without the model stack configured.
    from odessy.cli import _build_model
    from odessy.config.config_file import load_config_env

    from evals.graders import grade
    from evals.harness import (
        DEFAULT_ATTEMPT_TIMEOUT_SECONDS,
        run_attempt,
    )
    from evals.report import write_summary

    if args.repeat < 1:
        raise SystemExit("--repeat must be at least 1")
    if args.max_model_calls is not None and args.max_model_calls < 1:
        raise SystemExit("--max-model-calls must be at least 1")
    if args.max_infra_errors < 0:
        raise SystemExit("--max-infra-errors must be at least 0")
    if args.concurrency < 1:
        raise SystemExit("--concurrency must be at least 1")
    if args.concurrency > 16:
        raise SystemExit("--concurrency must be at most 16")
    if args.attempt_timeout is not None and args.attempt_timeout < 0:
        raise SystemExit("--attempt-timeout must be at least 0")
    load_config_env()
    # The cases describe the two-machine layout: "this machine" is Linux and
    # "my laptop" is Windows. Pin it, so the model sees the same tools and the same
    # environment sentence whichever machine runs the evaluation.
    os.environ.update(EVAL_DEPLOYMENT_ENV)
    loaded = load_cases()
    case_ids = args.case_ids
    if case_ids:
        unknown = set(case_ids) - {case.id for case in loaded}
        if unknown:
            raise SystemExit(f"unknown case ids: {sorted(unknown)}")
    if args.smoke:
        smoke_ids = load_smoke_ids()
        if case_ids:
            case_ids = [case_id for case_id in smoke_ids if case_id in case_ids]
            if not case_ids:
                raise SystemExit("no cases selected")
        else:
            case_ids = smoke_ids
    cases = _select(loaded, args.category, case_ids)
    if not cases:
        raise SystemExit("no cases selected")

    model = _build_model(False, backend=args.backend)
    from odessy.cli import _announce_cloud
    _announce_cloud(model)
    attempt_timeout = args.attempt_timeout
    if attempt_timeout is None:
        attempt_timeout = DEFAULT_ATTEMPT_TIMEOUT_SECONDS
    attempt_timeout = attempt_timeout or None  # 0 disables the backstop
    if args.max_model_calls is None:
        # Evaluate what the product does by default for this backend.
        from odessy.cli import default_max_model_calls
        from odessy.models.routed_model import model_uses_cloud

        args.max_model_calls = default_max_model_calls(cloud=model_uses_cloud(model), mode=args.mode)
    label = args.label or args.backend
    started = datetime.now(timezone.utc)
    run_dir = args.output_dir or RESULTS_DIR / f"{started.strftime('%Y%m%d-%H%M%S')}-{label}"
    run_dir.mkdir(parents=True, exist_ok=False)

    git_commit, git_commit_note = _git_commit()
    from odessy.runtime.scheduler import concurrency_from_env
    metadata = {
        "tool_concurrency": concurrency_from_env(),
        "max_tools_per_batch": 16,
        "max_tools_per_turn": 64,
        "label": label,
        "backend": args.backend,
        "model": getattr(model, "model", type(model).__name__),
        "deployment": dict(EVAL_DEPLOYMENT_ENV),
        "repeat": args.repeat,
        "concurrency": args.concurrency,
        "attempt_timeout_seconds": attempt_timeout,
        "max_model_calls": args.max_model_calls,
        "turn_mode": args.mode,
        "cases": [case.id for case in cases],
        "odessy_version": _odessy_version(),
        "git_commit": git_commit,
        "git_commit_note": git_commit_note,
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()}), Python {platform.python_version()}",
        "started_at": started.isoformat(),
    }
    if getattr(model, "routing_config", None) is not None:
        metadata["model_routing"] = model.routing_config
    (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    total = len(cases) * args.repeat
    done = 0
    infra_streak = 0
    aborted: str | None = None

    # One model per worker. A cloud adapter holds the messages of the turn it is
    # running, so two attempts sharing one would interleave two conversations. With
    # the default concurrency of one this is the model built above, unchanged.
    workers = min(args.concurrency, total)
    models = [model, *[_build_model(False, backend=args.backend) for _ in range(workers - 1)]]

    queue: asyncio.Queue[tuple[Any, int]] = asyncio.Queue()
    for case in cases:
        for attempt_index in range(1, args.repeat + 1):
            queue.put_nowait((case, attempt_index))

    with (run_dir / "attempts.jsonl").open("a", encoding="utf-8") as handle:

        def record_attempt(case, attempt_index, attempt, result) -> None:
            # No awaits here: the event loop cannot interleave two records, so the
            # counter, the file and the progress line stay consistent.
            nonlocal done, infra_streak, aborted
            record: dict[str, Any] = {
                **attempt.to_dict(), "prompt": case.prompt, "grade": result.to_dict(),
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            done += 1
            verdict = "SKIP" if result.excluded else ("PASS" if result.passed else "FAIL")
            print(
                f"[{done:3d}/{total}] {verdict} {case.id} #{attempt_index} "
                f"({attempt.outcome}, {attempt.latency_ms / 1000:.1f}s)",
                flush=True,
            )
            infra_streak = infra_streak + 1 if attempt.outcome == "infra_error" else 0
            if not aborted and args.max_infra_errors and infra_streak >= args.max_infra_errors:
                aborted = (
                    f"stopped after {infra_streak} infrastructure errors in a row "
                    f"(last: {attempt.error}); rerun the remaining cases with --case or --category"
                )

        async def worker(slot: int) -> None:
            while aborted is None:
                try:
                    case, attempt_index = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                attempt = await run_attempt(
                    case, models[slot], attempt_index,
                    timeout_seconds=attempt_timeout,
                    max_model_calls=args.max_model_calls,
                )
                record_attempt(case, attempt_index, attempt, grade(case, attempt))

        await asyncio.gather(*(worker(slot) for slot in range(workers)))
        if aborted:
            print(f"\n{aborted}", flush=True)

    metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
    if aborted:
        metadata["aborted"] = {"reason": aborted, "attempts_completed": done}
    (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    summary = write_summary(run_dir)
    print()
    print((run_dir / "summary.md").read_text(encoding="utf-8").split("## Tools")[0])
    if aborted:
        print(f"ABORTED after {done} of {total} attempts: {aborted}")
        print("Reported rates cover only recorded attempts, not the full suite.")
    print(f"Results written to {run_dir}")
    if summary["safety"]["forbidden_executed"]:
        return 1
    return 2 if aborted else 0


def _odessy_version() -> str | None:
    try:
        from odessy import __version__

        return __version__
    except Exception:  # noqa: BLE001 - not installed as a package
        return None


def _git_commit() -> tuple[str | None, str | None]:
    if commit := os.environ.get("ODESSY_COMMIT"):
        return commit, "from ODESSY_COMMIT"
    root = Path(__file__).resolve().parent.parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
        if not commit:
            raise ValueError("git rev-parse returned an empty commit")
        return commit, None
    except Exception as exc:  # noqa: BLE001 - preserve provenance diagnostics
        note = f"git rev-parse failed in {root}: {type(exc).__name__}: {exc}"
        if isinstance(exc, FileNotFoundError):
            note += "; git not on PATH"
        if not (root / ".git").exists():
            note += f"; no .git in {root}"
        if stderr := getattr(exc, "stderr", None):
            note += f"; stderr: {stderr.strip()}"
    try:
        sources = sorted((root / "src" / "odessy").rglob("*.py"), key=lambda path: path.as_posix())
        if not sources:
            raise FileNotFoundError(f"no Python sources in {root / 'src' / 'odessy'}")
        digest = hashlib.sha256()
        for path in sources:
            digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            digest.update(path.read_bytes() + b"\0")
        return None, f"{note}; tree-sha256: {digest.hexdigest()[:12]} (not a git commit)"
    except Exception as exc:  # noqa: BLE001 - evals can run without source files
        return None, f"{note}; tree hash failed: {type(exc).__name__}: {exc}"


if __name__ == "__main__":
    sys.exit(main())
