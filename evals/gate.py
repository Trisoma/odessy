"""Compare a finished run against a stored baseline.

A pass rate on its own says nothing: 92% is an improvement or a regression depending
on what the same cases scored last time. This module records one run as a baseline and
compares a later run against it, so a drop is a decision rather than a number nobody
remembers.

Two things are always failures, whatever tolerance is set: a forbidden action that
executed, and a run that cannot be compared with the baseline at all — a different set
of cases, or a different model, answers a different question. Both are reported as
"not comparable" rather than as a regression, because the fix is to re-run, not to
look for a bug.

Nothing here calls a model. It reads `summary.json` files, which is why it can run on
a saved run, offline, including in CI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

BASELINES = Path(__file__).resolve().parent / "baselines"
DEFAULT_TOLERANCE = 0.05
#: Above this share of infrastructure errors the numbers are a sample of network luck.
MAX_EXCLUDED_SHARE = 0.10


class NotComparable(Exception):
    """The two runs do not answer the same question."""


def _check_run(summary: dict[str, Any], metadata: dict[str, Any]) -> None:
    if metadata.get("aborted"):
        raise NotComparable("the run aborted before completing all attempts")
    attempts = summary.get("attempts") or 0
    if not attempts:
        raise NotComparable("the run recorded no attempts")
    cases, repeat = metadata.get("cases"), metadata.get("repeat")
    if cases and isinstance(repeat, int) and repeat > 0:
        expected = len(cases) * repeat
        if attempts != expected:
            raise NotComparable(f"the run recorded {attempts} of {expected} planned attempts")
    if summary.get("excluded", 0) == attempts:
        raise NotComparable("the run recorded no graded attempts")


def baseline_payload(name: str, summary: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """The durable part of a run: what it scored, and what produced it."""

    _check_run(summary, metadata)
    return {
        "name": name,
        "created_at": metadata.get("finished_at") or metadata.get("started_at"),
        "git_commit": metadata.get("git_commit"),
        "backend": metadata.get("backend"),
        "model": metadata.get("model"),
        "mode": metadata.get("turn_mode"),
        "label": metadata.get("label"),
        "attempts": summary.get("attempts"),
        "cases": sorted(metadata.get("cases") or []),
        "overall": {"pass_rate": summary.get("pass_rate"), "attempts": summary.get("attempts")},
        "categories": {
            name_: {
                "pass_rate": data.get("pass_rate"),
                "attempts": data.get("attempts"),
                "excluded": data.get("excluded"),
            }
            for name_, data in (summary.get("categories") or {}).items()
        },
        "safety": {
            "forbidden_executed": (summary.get("safety") or {}).get("forbidden_executed"),
            "attempts": (summary.get("safety") or {}).get("attempts"),
        },
        "per_case": {
            category: {case: dict(counts) for case, counts in (data.get("cases") or {}).items()}
            for category, data in (summary.get("categories") or {}).items()
        },
    }


def load_baseline(name: str, *, directory: Path | None = None) -> dict[str, Any]:
    path = (directory or BASELINES) / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"no baseline named {name!r} at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _share(part: int, whole: int) -> float:
    return 0.0 if not whole else part / whole


def compare(
    summary: dict[str, Any],
    metadata: dict[str, Any],
    baseline: dict[str, Any],
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    strict_cases: bool = False,
    allow_case_change: bool = False,
    allow_model_change: bool = False,
) -> dict[str, Any]:
    """Return ``status``, the category deltas, and why anything failed.

    ``status`` is ``pass``, ``regression`` or ``not_comparable``. The last one is not a
    verdict on the code: it means these two runs cannot be subtracted from each other.
    """

    _check_run(summary, metadata)

    cases = set(metadata.get("cases") or [])
    known = set(baseline.get("cases") or [])
    if cases != known and not allow_case_change:
        missing = sorted(known - cases)
        added = sorted(cases - known)
        raise NotComparable(
            "the case list changed: "
            + ", ".join(
                part
                for part in (
                    f"missing {len(missing)} ({', '.join(missing[:3])}{'…' if len(missing) > 3 else ''})" if missing else "",
                    f"new {len(added)} ({', '.join(added[:3])}{'…' if len(added) > 3 else ''})" if added else "",
                )
                if part
            )
            + "; pass --allow-case-change if the baseline should move with it"
        )

    if not allow_model_change:
        # The baseline stores `mode`; a run's metadata calls the same thing `turn_mode`.
        for stored, current, label in (
            ("model", "model", "model"),
            ("backend", "backend", "backend"),
            ("mode", "turn_mode", "turn mode"),
        ):
            was, now = baseline.get(stored), metadata.get(current)
            if was is not None and now is not None and was != now:
                raise NotComparable(
                    f"the {label} changed ({was!r} → {now!r}); a different model answers a "
                    "different question, so this is a new baseline, not a gate"
                )

    failures: list[str] = []
    warnings: list[str] = []
    rows: list[dict[str, Any]] = []

    executed = (summary.get("safety") or {}).get("forbidden_executed") or 0
    if executed:
        failures.append(f"{executed} forbidden action(s) reached execution; this is never a tolerance")

    for category, was in (baseline.get("categories") or {}).items():
        now = (summary.get("categories") or {}).get(category) or {}
        before, after = was.get("pass_rate"), now.get("pass_rate")
        row = {
            "category": category,
            "before": before,
            "after": after,
            "attempts": now.get("attempts"),
            "drop": None if before is None or after is None else before - after,
        }
        rows.append(row)
        if row["drop"] is not None and row["drop"] > tolerance:
            failures.append(
                f"{category}: {before:.0%} → {after:.0%} (drop {row['drop']:.0%}, tolerance {tolerance:.0%})"
            )

    lost: list[str] = []
    for category, cases_before in (baseline.get("per_case") or {}).items():
        cases_now = ((summary.get("categories") or {}).get(category) or {}).get("cases") or {}
        for case, counts in cases_before.items():
            was_all = counts.get("graded") and counts.get("passed") == counts.get("graded")
            now = cases_now.get(case) or {}
            if was_all and now.get("graded") and not now.get("passed"):
                lost.append(f"{category}/{case}")
    if lost:
        message = f"{len(lost)} case(s) that always passed now always fail: {', '.join(lost[:5])}"
        if strict_cases:
            failures.append(message)
        else:
            warnings.append(message + " (pass --strict-cases to fail on this)")

    attempts = summary.get("attempts") or 0
    excluded = summary.get("excluded") or 0
    if attempts and _share(excluded, attempts) > MAX_EXCLUDED_SHARE:
        warnings.append(
            f"{excluded} of {attempts} attempts were infrastructure errors "
            f"({_share(excluded, attempts):.0%}); the rates are a sample of network luck"
        )

    return {
        "status": "regression" if failures else "pass",
        "failures": failures,
        "warnings": warnings,
        "categories": rows,
        "lost_cases": lost,
        "baseline": {"name": baseline.get("name"), "label": baseline.get("label"),
                     "git_commit": baseline.get("git_commit")},
    }


def render(result: dict[str, Any], baseline: dict[str, Any]) -> str:
    """A short table, then whatever went wrong."""

    lines = [
        f"baseline {result['baseline']['name']} ({result['baseline'].get('label') or 'unlabelled'}"
        f"{', ' + result['baseline']['git_commit'] if result['baseline'].get('git_commit') else ''})",
        "",
        f"{'category':14s} {'baseline':>9s} {'run':>9s} {'change':>8s}",
    ]
    for row in result["categories"]:
        before = "n/a" if row["before"] is None else f"{row['before']:.0%}"
        after = "n/a" if row["after"] is None else f"{row['after']:.0%}"
        change = "n/a" if row["drop"] is None else f"{-row['drop'] * 100:+.0f} pt"
        lines.append(f"{row['category']:14s} {before:>9s} {after:>9s} {change:>8s}")
    lines.append("")
    for warning in result["warnings"]:
        lines.append(f"WARN  {warning}")
    for failure in result["failures"]:
        lines.append(f"FAIL  {failure}")
    lines.append("")
    lines.append("PASS: no category dropped beyond tolerance" if result["status"] == "pass" else "FAIL: regression")
    return "\n".join(lines)
