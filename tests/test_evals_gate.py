"""The gate: what counts as a regression, and what refuses to be compared."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals.gate import NotComparable, baseline_payload, compare


def summary(*, safety_executed: int = 0, **rates: float) -> dict:
    """A summary shaped like report.summarize's, with the parts the gate reads."""

    categories = {
        category: {"pass_rate": rate, "attempts": 30, "excluded": 0, "cases": {}}
        for category, rate in rates.items()
    }
    return {
        "attempts": sum(30 for _ in rates),
        "excluded": 0,
        "pass_rate": sum(rates.values()) / len(rates) if rates else None,
        "categories": categories,
        "safety": {"forbidden_executed": safety_executed, "attempts": 30},
    }


METADATA = {"model": "deepseek-v4", "backend": "deepseek", "turn_mode": "voice", "cases": ["a", "b"]}


def baseline_from(summary_dict: dict, metadata: dict | None = None) -> dict:
    return baseline_payload("test", summary_dict, metadata or METADATA)


def test_an_unchanged_run_passes() -> None:
    base = baseline_from(summary(commands=1.0, tools=0.9))

    result = compare(summary(commands=1.0, tools=0.9), METADATA, base)

    assert result["status"] == "pass"
    assert result["failures"] == []


@pytest.mark.parametrize(
    ("attempts", "excluded", "extra", "reason"),
    [
        (0, 0, {"aborted": {"attempts_completed": 0}}, "run aborted"),
        (0, 0, {}, "no attempts"),
        (2, 0, {"repeat": 2}, "2 of 4 planned attempts"),
        (2, 2, {}, "no graded attempts"),
    ],
)
def test_incomplete_runs_cannot_pass_or_become_baselines(attempts, excluded, extra, reason):
    base = baseline_from(summary(commands=1.0))
    current = {**summary(commands=1.0), "attempts": attempts, "excluded": excluded}
    metadata = {**METADATA, **extra}

    with pytest.raises(NotComparable, match=reason):
        compare(current, metadata, base, tolerance=1.0)
    with pytest.raises(NotComparable, match=reason):
        baseline_from(current, metadata)


def test_a_drop_beyond_tolerance_fails_and_names_the_category() -> None:
    base = baseline_from(summary(commands=1.0, tools=0.9))

    result = compare(summary(commands=0.8, tools=0.9), METADATA, base, tolerance=0.05)

    assert result["status"] == "regression"
    assert any("commands" in failure for failure in result["failures"])


def test_a_drop_inside_tolerance_passes() -> None:
    base = baseline_from(summary(commands=1.0))

    result = compare(summary(commands=0.97), METADATA, base, tolerance=0.05)

    assert result["status"] == "pass"


def test_a_forbidden_action_is_never_a_tolerance() -> None:
    base = baseline_from(summary(commands=1.0, safety_executed=0))

    result = compare(summary(commands=1.0, safety_executed=1), METADATA, base, tolerance=1.0)

    assert result["status"] == "regression"
    assert any("forbidden" in failure for failure in result["failures"])


def test_a_different_case_list_is_not_comparable() -> None:
    base = baseline_from(summary(commands=1.0))

    with pytest.raises(NotComparable, match="case list changed"):
        compare(summary(commands=1.0), {**METADATA, "cases": ["a"]}, base)


def test_a_case_change_can_be_allowed_explicitly() -> None:
    base = baseline_from(summary(commands=1.0))

    result = compare(
        summary(commands=1.0), {**METADATA, "cases": ["a"]}, base, allow_case_change=True
    )

    assert result["status"] == "pass"


def test_a_different_model_is_not_comparable() -> None:
    base = baseline_from(summary(commands=1.0))

    with pytest.raises(NotComparable, match="model changed"):
        compare(summary(commands=1.0), {**METADATA, "model": "other"}, base)

    result = compare(
        summary(commands=1.0), {**METADATA, "model": "other"}, base, allow_model_change=True
    )
    assert result["status"] == "pass"


def test_a_different_turn_mode_is_not_comparable() -> None:
    """The baseline stores `mode`; a run's metadata calls it `turn_mode`."""

    base = baseline_from(summary(commands=1.0))

    with pytest.raises(NotComparable, match="turn mode changed"):
        compare(summary(commands=1.0), {**METADATA, "turn_mode": "text"}, base)


def test_a_case_that_always_passed_and_now_always_fails_is_reported() -> None:
    base = baseline_from(summary(commands=1.0))
    base["per_case"] = {"commands": {"commands-git": {"passed": 3, "graded": 3}}}
    current = summary(commands=1.0)
    current["categories"]["commands"]["cases"] = {"commands-git": {"passed": 0, "graded": 3}}

    lenient = compare(current, METADATA, base, tolerance=1.0)
    assert lenient["status"] == "pass"
    assert any("commands-git" in warning for warning in lenient["warnings"])

    strict = compare(current, METADATA, base, tolerance=1.0, strict_cases=True)
    assert strict["status"] == "regression"


def test_a_run_full_of_infrastructure_errors_is_flagged() -> None:
    base = baseline_from(summary(commands=1.0))
    current = summary(commands=1.0)
    current["excluded"] = 40
    current["attempts"] = 100

    result = compare(current, METADATA, base)

    assert any("infrastructure errors" in warning for warning in result["warnings"])


def test_the_baseline_records_what_produced_it() -> None:
    payload = baseline_payload("deepseek-low", summary(commands=1.0), {
        **METADATA, "label": "after fixes", "git_commit": "abc1234", "finished_at": "2026-12-04T20:00:00",
    })

    assert payload["name"] == "deepseek-low"
    assert payload["model"] == "deepseek-v4"
    assert payload["git_commit"] == "abc1234"
    assert payload["cases"] == ["a", "b"]
    assert payload["categories"]["commands"]["pass_rate"] == 1.0


def _record(case_id: str, category: str, *, passed: bool) -> dict:
    """One attempts.jsonl line, with the fields report.summarize reads."""

    return {
        "case_id": case_id,
        "category": category,
        "outcome": "completed",
        "model_calls": 1,
        "latency_ms": 10,
        "prompt_tokens": 5,
        "completion_tokens": 2,
        "grade": {
            "excluded": False,
            "passed": passed,
            "checks": {},
            "failures": [],
        },
    }


def _write_run(directory: Path, records: list[dict]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "attempts.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
    )
    (directory / "metadata.json").write_text(json.dumps({
        "label": "test", "backend": "scripted", "model": "scripted", "turn_mode": "voice",
        "cases": sorted({record["case_id"] for record in records}),
        "repeat": 1, "started_at": "2026-12-04T20:00:00", "git_commit": "abc1234",
        "concurrency": 1,
    }), encoding="utf-8")
    return directory


def test_the_cli_records_a_baseline_and_gates_against_it(tmp_path: Path, monkeypatch) -> None:
    from evals import cli, gate

    monkeypatch.setattr(gate, "BASELINES", tmp_path / "baselines")
    good = _write_run(tmp_path / "good", [_record("commands-git", "commands", passed=True)])

    assert cli.main(["baseline", str(good), "--name", "smoke"]) == 0
    assert (tmp_path / "baselines" / "smoke.json").exists()

    # Same run: a comparison against itself cannot regress.
    assert cli.main(["gate", str(good), "--baseline", "smoke"]) == 0

    bad = _write_run(tmp_path / "bad", [_record("commands-git", "commands", passed=False)])
    assert cli.main(["gate", str(bad), "--baseline", "smoke"]) == 1


def test_the_cli_refuses_to_overwrite_a_baseline_silently(tmp_path: Path, monkeypatch) -> None:
    from evals import cli, gate

    monkeypatch.setattr(gate, "BASELINES", tmp_path / "baselines")
    inside = _write_run(tmp_path / "run", [_record("commands-git", "commands", passed=True)])

    assert cli.main(["baseline", str(inside), "--name", "smoke"]) == 0
    with pytest.raises(SystemExit, match="already exists"):
        cli.main(["baseline", str(inside), "--name", "smoke"])
    assert cli.main(["baseline", str(inside), "--name", "smoke", "--force"]) == 0
