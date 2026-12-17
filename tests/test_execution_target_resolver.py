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
    resolver = ExecutionTargetResolver((server,), delegation_jobs=jobs)
    target = resolver.identity(_Action("agent.delegate", host="peer-a"), {"agent.delegate": (None, server)})
    assert target["host"] == "peer-a"


def test_a_missing_delegation_preflight_provider_fails_closed() -> None:
    server = _Server()
    resolver = ExecutionTargetResolver((server,))
    with pytest.raises(PermissionError, match="Delegation target preflight is unavailable"):
        resolver.identity(_Action("agent.delegate"), {"agent.delegate": (None, server)})
