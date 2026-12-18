"""Regression tests for HarnessProcess frame validation, bool IDs, and guard fail-closed."""
from __future__ import annotations

import io
import json
import queue
from pathlib import Path

import pytest

from odessy.runtime_backends.harness.config import HarnessConfig
from odessy.runtime_backends.harness.process import HarnessProcess, HarnessProtocolError


class _FakeStdin:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, data: str) -> int:
        self.lines.append(data)
        return len(data)

    def flush(self) -> None:
        pass


class _FakePopen:
    def __init__(self) -> None:
        self.stdin = _FakeStdin()
        self.stdout = io.StringIO("")
        self.stderr = io.StringIO("")
        self.pid = 12345

    def poll(self):
        return None


def _make_process(tmp_path: Path, *, on_request=None) -> HarnessProcess:
    cfg = HarnessConfig(
        command=(str(tmp_path / "fake"),),
        workspace=tmp_path,
        home=tmp_path / "home",
        profile="test",
    )
    proc = HarnessProcess(cfg, on_request=on_request)
    proc._process = _FakePopen()  # type: ignore[assignment]
    return proc


def test_dispatch_rejects_bool_reply_id_without_resolving_request_one(tmp_path):
    """A reply with id=True must not pop/resolve pending request id=1."""
    proc = _make_process(tmp_path)
    waiter: queue.Queue[dict] = queue.Queue(maxsize=1)
    proc._pending[1] = waiter

    proc._dispatch({"jsonrpc": "2.0", "id": True, "result": {"hijacked": True}})

    assert proc.malformed_frames == 1
    assert 1 in proc._pending
    assert waiter.empty()


@pytest.mark.parametrize("bad_id", [[1], {"nested": 1}, True, False, None, 1.5])
def test_dispatch_diagnoses_unhashable_or_invalid_server_request_id(tmp_path, bad_id):
    """Unhashable or invalid server-request ids must be counted as malformed, not crash."""
    seen = []
    proc = _make_process(tmp_path, on_request=lambda rid, m, p: seen.append((rid, m, p)))

    proc._dispatch({"jsonrpc": "2.0", "id": bad_id, "method": "session/request_permission"})

    assert proc.malformed_frames == 1
    assert seen == []


@pytest.mark.parametrize("bad_method", [None, "", 123, ["x"]])
def test_dispatch_rejects_invalid_method_frames(tmp_path, bad_method):
    proc = _make_process(tmp_path)
    proc._dispatch({"jsonrpc": "2.0", "id": 1, "method": bad_method})
    assert proc.malformed_frames == 1


def test_dispatch_refuses_server_request_with_non_mapping_params(tmp_path):
    seen = []
    proc = _make_process(tmp_path, on_request=lambda rid, m, p: seen.append((rid, m, p)))

    proc._dispatch({"jsonrpc": "2.0", "id": 7, "method": "custom/op", "params": [1, 2]})

    assert proc.malformed_frames == 1
    assert seen == []
    assert proc.refused_requests() == [{"method": "custom/op", "id": 7}]
    written = json.loads(proc._process.stdin.lines[-1])  # type: ignore[union-attr]
    assert written["id"] == 7
    assert written["error"]["code"] == -32601


def test_respond_guard_non_mapping_fails_closed(tmp_path):
    proc = _make_process(tmp_path)

    ok = proc.respond(
        9,
        {"result": {"outcome": {"outcome": "selected"}}},
        guard=lambda _p: "not-a-mapping",  # type: ignore[arg-type, return-value]
    )

    assert ok is True
    written = json.loads(proc._process.stdin.lines[-1])  # type: ignore[union-attr]
    assert written == {
        "jsonrpc": "2.0",
        "id": 9,
        "result": {"outcome": {"outcome": "cancelled"}},
    }


def test_call_error_rejects_bool_rpc_code_and_normalizes_remote_detail(tmp_path):
    proc = _make_process(tmp_path)

    def _inject_reply() -> None:
        proc._dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {"code": True, "message": None},
            }
        )

    with pytest.raises(HarnessProtocolError) as exc_info:
        proc.call("initialize", {}, timeout=1.0, on_sent=_inject_reply)

    assert exc_info.value.rpc_code is None
    assert isinstance(exc_info.value.remote_detail, str)
    assert exc_info.value.remote_detail == ""

@pytest.mark.parametrize("frame", [
    {"method": False, "params": {"document": "PRIVATE_DOCUMENT_MARKER"}},
    {"method": "custom/op", "id": ["PRIVATE_DOCUMENT_MARKER"]},
    {"method": "custom/op", "id": 7, "params": ["PRIVATE_DOCUMENT_MARKER"]},
    {"id": True, "result": {"document": "PRIVATE_DOCUMENT_MARKER"}},
    {"id": 7, "document": "PRIVATE_DOCUMENT_MARKER"},
])
def test_malformed_frame_diagnostics_exclude_private_payload(tmp_path, frame):
    proc = _make_process(tmp_path)
    waiter = queue.Queue(maxsize=1)
    proc._pending[7] = waiter
    proc._dispatch(frame)
    assert proc.malformed_frames == 1
    assert proc.diagnostics()
    assert "PRIVATE_DOCUMENT_MARKER" not in "\n".join(proc.diagnostics())
    assert waiter.empty()
    assert 7 in proc._pending


@pytest.mark.parametrize("line", [
    'PRIVATE_DOCUMENT_MARKER not-json',
    '["PRIVATE_DOCUMENT_MARKER"]',
])
def test_stdout_parse_diagnostics_exclude_private_payload(tmp_path, monkeypatch, line):
    proc = _make_process(tmp_path)
    proc._process.stdout = io.StringIO(line + "\n")
    monkeypatch.setattr(proc, "_on_stream_end", lambda _which: None)
    proc._read_stdout()
    assert proc.malformed_frames == 1
    assert proc.diagnostics()
    assert "PRIVATE_DOCUMENT_MARKER" not in "\n".join(proc.diagnostics())
