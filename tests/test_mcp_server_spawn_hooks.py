from __future__ import annotations

from pathlib import Path
from typing import Any

from odessy.tools.mcp_server import build_odessy_mcp_server


def _call_terminal_run(server: Any, **arguments: Any) -> dict[str, Any]:
    tool = server._tool_manager.get_tool("terminal.run")
    assert tool is not None
    return tool.fn(**arguments)


def test_terminal_run_invokes_spawn_hooks_without_session_policy(tmp_path: Path) -> None:
    events: list[str] = []
    spawned: list[Any] = []

    server = build_odessy_mcp_server(
        workspace_root=tmp_path,
        before_spawn=lambda: events.append("before_spawn"),
        on_spawn=lambda proc: (events.append("on_spawn"), spawned.append(proc)),
    )

    result = _call_terminal_run(server, command="echo hello")

    assert result["status"] == "ok"
    assert "hello" in result["stdout"]
    assert events == ["before_spawn", "on_spawn"]
    assert len(spawned) == 1


def test_terminal_run_runs_verdict_validate_without_session_policy(tmp_path: Path) -> None:
    calls: list[str] = []

    class _Ticket:
        def validate(self) -> None:
            calls.append("validate")

    server = build_odessy_mcp_server(
        workspace_root=tmp_path,
        authorize=lambda _name, _args: ("confirm", _Ticket()),
        consent=lambda _details: (True, "ok"),
        before_spawn=lambda: calls.append("before_spawn"),
    )

    result = _call_terminal_run(server, command="echo validated")

    assert result["status"] == "ok"
    assert calls == ["before_spawn", "validate"]


def test_terminal_run_refuses_when_dispatch_guard_raises_without_session_policy(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "should_not_exist.txt"

    class _ExpiredTicket:
        def validate(self) -> None:
            raise ValueError("approval expired")

    server = build_odessy_mcp_server(
        workspace_root=tmp_path,
        authorize=lambda _name, _args: ("confirm", _ExpiredTicket()),
        consent=lambda _details: (True, "ok"),
    )

    result = _call_terminal_run(server, command=f"touch {marker.name}")

    assert result["status"] == "refused"
    assert "approval expired" in result["stderr"]
    assert not marker.exists()
