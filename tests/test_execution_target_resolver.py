"""The execution-target resolver is testable without building an agent."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from odessy.runtime.execution_target import ExecutionTargetResolver
from odessy.tools.paired import PairedHost


class _Action:
    def __init__(self, name: str, **arguments):
        self.name = name
        self.arguments = arguments


class _Server:
    def __init__(self, name=None, metadata=None):
        self.config = type("Config", (), {"name": name, "target_metadata": metadata or {}})() if name else None


def test_identity_of_a_local_server() -> None:
    server = _Server()
    resolver = ExecutionTargetResolver((server,))
    target = resolver.identity(_Action("filesystem.read"), {"filesystem.read": (None, server)})

    assert target["host"] == "local"
    assert target["server_identity"] == str(id(server))
    assert target["transport"] == "_Server"


def test_identity_of_a_laptop_and_a_paired_host() -> None:
    laptop = _Server()
    fingerprint = "a" * 64
    paired = PairedHost("lab-pi", Path("odessy-link"), fingerprint, 7).server()
    resolver = ExecutionTargetResolver((laptop, paired))
    registry = {"laptop.terminal.run": (None, laptop), "pi.filesystem.read": (None, paired)}

    assert resolver.identity(_Action("laptop.terminal.run"), registry)["host"] == "laptop"
    paired_target = resolver.identity(_Action("pi.filesystem.read"), registry)
    assert paired_target["host"] == "lab-pi"
    assert paired_target["server_identity"] == str(id(paired))
    assert paired_target["transport"] == "odessy-link"
    assert paired_target["paired_alias"] == "lab-pi"
    assert paired_target["paired_fingerprint_sha256"] == fingerprint
    assert paired_target["paired_grant_revision"] == "7"


def test_a_declared_target_is_allowed() -> None:
    server = _Server()
    resolver = ExecutionTargetResolver((server,))
    resolver.assert_authorized("notes.search", {"notes.search": (None, server)})


def test_an_undeclared_target_is_refused() -> None:
    declared = _Server()
    stray = _Server()
    resolver = ExecutionTargetResolver((declared,))
    with pytest.raises(PermissionError, match="not a declared execution target"):
        resolver.assert_authorized("notes.search", {"notes.search": (None, stray)})


def test_an_unknown_tool_is_left_to_the_dispatcher() -> None:
    resolver = ExecutionTargetResolver(())
    resolver.assert_authorized("does.not.exist", {})


def test_delegation_targets_use_the_injected_preflight() -> None:
    server = _Server()
    jobs = SimpleNamespace(preflight_submission=lambda *, host: {"host": host})
    runs = SimpleNamespace(
        preflight_start=lambda *, host: {"host": host, "stage": "run-start"},
        preflight_continue=lambda *, run_id: {"run_id": run_id, "stage": "run-continue"},
    )
    plan_runs = SimpleNamespace(
        preflight_plan=lambda *, host: {"host": host, "stage": "plan-start"},
        preflight_continue=lambda *, plan_id: {"plan_id": plan_id, "stage": "plan-continue"},
    )
    resolver = ExecutionTargetResolver(
        (server,), delegation_jobs=jobs, delegation_runs=runs, delegation_plan_runs=plan_runs
    )
    cases = (
        (_Action("agent.delegate", host="peer-a"), {"host": "peer-a"}),
        (_Action("agent.run", host="peer-b"), {"host": "peer-b", "stage": "run-start"}),
        (_Action("agent.run_continue", run_id="run-1"), {"run_id": "run-1", "stage": "run-continue"}),
        (_Action("agent.plan_run", host="peer-c"), {"host": "peer-c", "stage": "plan-start"}),
        (_Action("agent.plan_continue", plan_id="plan-1"), {"plan_id": "plan-1", "stage": "plan-continue"}),
    )
    for action, expected in cases:
        target = resolver.identity(action, {action.name: (None, server)})
        assert {key: target[key] for key in expected} == expected


@pytest.mark.parametrize(("name", "provider"), (
    ("agent.delegate", "Delegation"),
    ("agent.run", "Handoff"),
    ("agent.run_continue", "Handoff"),
    ("agent.plan_run", "Plan"),
    ("agent.plan_continue", "Plan"),
))
def test_a_missing_preflight_provider_fails_closed(name: str, provider: str) -> None:
    server = _Server()
    resolver = ExecutionTargetResolver((server,))
    with pytest.raises(PermissionError, match=f"{provider} target preflight is unavailable"):
        resolver.identity(_Action(name), {name: (None, server)})
