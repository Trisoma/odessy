"""The execution-target resolver is testable without building an agent."""

from __future__ import annotations

import pytest

from odessy.runtime.execution_target import ExecutionTargetResolver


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
    paired = _Server(name="lab-pi", metadata={"alias": "enrolled-pi"})
    resolver = ExecutionTargetResolver((laptop, paired))
    registry = {"laptop.terminal.run": (None, laptop), "pi.filesystem.read": (None, paired)}

    assert resolver.identity(_Action("laptop.terminal.run"), registry)["host"] == "laptop"
    paired_target = resolver.identity(_Action("pi.filesystem.read"), registry)
    assert paired_target["host"] == "lab-pi"
    assert paired_target["alias"] == "enrolled-pi"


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
    jobs = type("Jobs", (), {"preflight_submission": lambda self, **kw: {"host": kw["host"]}})()
    runs = type("Runs", (), {
        "preflight_start": lambda self, **kw: {"host": "run-host"},
        "preflight_continue": lambda self, **kw: {"host": "run-host"},
    })()
    plan_runs = type("PlanRuns", (), {
        "preflight_plan": lambda self, **kw: {"host": "plan-host"},
        "preflight_continue": lambda self, **kw: {"host": "plan-host"},
    })()
    resolver = ExecutionTargetResolver(
        (server,), delegation_jobs=jobs, delegation_runs=runs, delegation_plan_runs=plan_runs
    )
    registry = {
        "agent.delegate": (None, server),
        "agent.run": (None, server),
        "agent.plan_run": (None, server),
    }

    assert resolver.identity(_Action("agent.delegate", host="peer-a"), registry)["host"] == "peer-a"
    assert resolver.identity(_Action("agent.run"), registry)["host"] == "run-host"
    assert resolver.identity(_Action("agent.plan_run"), registry)["host"] == "plan-host"


def test_a_missing_preflight_provider_fails_closed() -> None:
    server = _Server()
    resolver = ExecutionTargetResolver((server,))
    with pytest.raises(PermissionError, match="preflight is unavailable"):
        resolver.identity(_Action("agent.delegate"), {"agent.delegate": (None, server)})
