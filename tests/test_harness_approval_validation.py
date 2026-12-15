"""Regression tests for HarnessApprovalBridge turn cleanup, bind guards, and guard_response."""
from __future__ import annotations

from pathlib import Path

import pytest

from odessy.runtime_backends.harness.approvals import (
    ApprovalBindError,
    HarnessApprovalBridge,
)


def _make_bridge(tmp_path: Path, *, is_closed=None):
    return HarnessApprovalBridge(
        workspace=tmp_path,
        identity=lambda: {"version": "0.2.1", "artifact": "pinned", "odessy_session": "s-1"},
        approver=lambda _details: (True, "resolved"),
        is_closed=is_closed,
    )


def _observe_call(bridge: HarnessApprovalBridge, call_id: str = "call-1") -> None:
    bridge.observe(
        {
            "method": "session/update",
            "params": {
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": call_id,
                    "title": "terminal.run",
                    "status": "in_progress",
                    "rawInput": {"command": "echo hi"},
                }
            },
        }
    )


def _permission_params(session_id: str = "acp-1", call_id: str = "call-1") -> dict:
    return {
        "sessionId": session_id,
        "toolCall": {"toolCallId": call_id},
        "options": [
            {"kind": "allow_once", "optionId": "allow"},
            {"kind": "reject_once", "optionId": "reject"},
        ],
    }


def test_begin_turn_clears_stale_live_bindings(tmp_path: Path) -> None:
    bridge = _make_bridge(tmp_path)
    bridge.begin_turn(1, session_id="acp-1")
    _observe_call(bridge, "call-1")
    bridge.bind("req-1", _permission_params("acp-1", "call-1"))
    assert bridge.snapshot()["pending"] == ["req-1"]

    bridge.begin_turn(2, session_id="acp-1")
    assert bridge.snapshot()["pending"] == []


def test_bind_rejects_unhashable_request_id_and_duplicate_request_id(tmp_path: Path) -> None:
    bridge = _make_bridge(tmp_path)
    bridge.begin_turn(1, session_id="acp-1")
    _observe_call(bridge, "call-1")
    _observe_call(bridge, "call-2")

    with pytest.raises(ApprovalBindError, match="unhashable"):
        bridge.bind(["bad-id"], _permission_params("acp-1", "call-1"))

    bridge.bind("req-1", _permission_params("acp-1", "call-1"))
    with pytest.raises(ApprovalBindError, match="already pending"):
        bridge.bind("req-1", _permission_params("acp-1", "call-2"))


def test_bind_rejects_when_transport_is_closed(tmp_path: Path) -> None:
    closed = [False]
    bridge = _make_bridge(tmp_path, is_closed=lambda: closed[0])
    bridge.begin_turn(1, session_id="acp-1")
    _observe_call(bridge, "call-1")
    closed[0] = True

    with pytest.raises(ApprovalBindError, match="closed"):
        bridge.bind("req-1", _permission_params("acp-1", "call-1"))


def test_guard_response_handles_non_mapping_payloads(tmp_path: Path) -> None:
    bridge = _make_bridge(tmp_path)
    bridge.begin_turn(1, session_id="acp-1")
    _observe_call(bridge, "call-1")
    bound = bridge.bind("req-1", _permission_params("acp-1", "call-1"))

    assert bridge.guard_response(bound, "not-a-dict") == "not-a-dict"  # type: ignore[arg-type]
    assert bridge.guard_response(bound, {"result": "bad"}) == {"result": "bad"}
    assert bridge.guard_response(bound, {"result": {"outcome": "bad"}}) == {
        "result": {"outcome": "bad"}
    }
