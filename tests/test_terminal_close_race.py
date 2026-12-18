"""Regression tests for LocalTerminalService.close revision race and _stop cleanup."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from odessy.application.terminals.service import LocalTerminalService, TerminalError


class _FakeBinding:
    local = True

    def __init__(self, root: Path) -> None:
        info = root.stat()
        self.root_path = root
        self.root_identity = (info.st_dev, info.st_ino)
        self.service_instance_id = 'svc-1'

    def is_authorized(self) -> bool:
        return True

    def identity(self) -> str:
        return 'id-1'


def _make_service(tmp_path: Path) -> LocalTerminalService:
    svc = object.__new__(LocalTerminalService)
    svc.inspector = SimpleNamespace(binding=lambda _sid: _FakeBinding(tmp_path))
    svc.mode_revision = None
    svc.handles = {}
    svc.closed_sessions = set()
    return svc


@pytest.mark.anyio
async def test_close_rejects_stale_revision_after_lock_contention(tmp_path: Path) -> None:
    svc = _make_service(tmp_path)
    lock = asyncio.Lock()
    stopped = False

    async def _fake_stop(_row):
        nonlocal stopped
        stopped = True

    svc._stop = _fake_stop
    row = {
        'id': 't1',
        'sid': 's1',
        'instance': 'svc-1',
        'identity': 'id-1',
        'mode_revision': None,
        'revision': 0,
        'status': 'running',
        'exit_code': None,
        'lock': lock,
    }
    svc.handles['t1'] = row

    async with lock:
        close_task = asyncio.create_task(svc.close('s1', 't1', expected_revision=0))
        await asyncio.sleep(0)
        # Simulate a concurrent mutation (e.g. resize) that advanced the revision
        # while close() was waiting for row['lock'].
        row['revision'] = 1

    with pytest.raises(TerminalError) as exc_info:
        await close_task

    assert exc_info.value.status == 409
    assert stopped is False
    assert row['revision'] == 1


@pytest.mark.anyio
async def test_stop_ignores_process_lookup_error_after_wait_timeout(tmp_path: Path, monkeypatch) -> None:
    svc = _make_service(tmp_path)
    wait_calls = 0

    class _RacyProcess:
        returncode = None
        stdin = None

        async def wait(self) -> int:
            nonlocal wait_calls
            wait_calls += 1
            self.returncode = 0
            return 0

        def kill(self) -> None:
            raise ProcessLookupError('process already exited')

    async def _fail_send(_row, _op, **_payload):
        raise TerminalError(503, 'ack failed')

    async def _timeout_wait_for(coro, _timeout):
        coro.close()
        raise asyncio.TimeoutError

    svc._send = _fail_send
    monkeypatch.setattr(asyncio, 'wait_for', _timeout_wait_for)

    pump = asyncio.create_task(asyncio.sleep(0))
    row = {
        'id': 't2',
        'sid': 's1',
        'process': _RacyProcess(),
        'status': 'running',
        'pump': pump,
    }

    await svc._stop(row)

    assert row['status'] == 'exited'
    assert wait_calls == 1


def _make_pump_service(tmp_path):
    node = tmp_path / "node"
    node.write_text("", encoding="utf-8")
    helper = tmp_path / "helper.js"
    helper.write_text("", encoding="utf-8")
    mod_dir = tmp_path / "modules" / "node-pty"
    mod_dir.mkdir(parents=True)
    (mod_dir / "package.json").write_text(
        json.dumps({"version": "1.1.0"}),
        encoding="utf-8",
    )
    native_binary = mod_dir / "conpty.node"
    native_binary.write_bytes(b"test-conpty")
    digest = hashlib.sha256(b"test-conpty").hexdigest()
    helper.with_name("dependency-receipt.json").write_text(
        json.dumps({"native_sha256": [{"path": "conpty.node", "sha256": digest}]}),
        encoding="utf-8",
    )
    return LocalTerminalService(
        inspector=SimpleNamespace(),
        request_grant=lambda *_args: True,
        node=node,
        module_root=tmp_path / "modules",
        helper=helper,
    )


class _FakeStdout:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)

    async def readline(self) -> bytes:
        return self._lines.pop(0) if self._lines else b""


def test_init_rejects_non_dict_package_metadata_with_terminal_error(tmp_path) -> None:
    node = tmp_path / "node"
    node.write_text("", encoding="utf-8")
    helper = tmp_path / "helper.js"
    helper.write_text("", encoding="utf-8")
    helper.with_name("dependency-receipt.json").write_text("{}", encoding="utf-8")
    mod_dir = tmp_path / "modules" / "node-pty"
    mod_dir.mkdir(parents=True)
    (mod_dir / "package.json").write_text("[]", encoding="utf-8")

    with pytest.raises(TerminalError) as exc_info:
        LocalTerminalService(
            inspector=SimpleNamespace(),
            request_grant=lambda *_args: True,
            node=node,
            module_root=tmp_path / "modules",
            helper=helper,
        )
    assert exc_info.value.status == 501


def test_pump_ignores_duplicate_ready_and_unhashable_id(tmp_path) -> None:
    service = _make_pump_service(tmp_path)

    async def run() -> None:
        loop = asyncio.get_running_loop()
        row = {
            "process": SimpleNamespace(
                stdout=_FakeStdout(
                    [
                        b'{"event":"ready"}\n',
                        b'{"event":"ready"}\n',
                        b'{"event":"ack","id":["unhashable"]}\n',
                        b'{"event":"exit","code":0}\n',
                    ]
                )
            ),
            "buffer": b"",
            "start": 0,
            "ready": loop.create_future(),
            "pending": {},
            "status": "running",
            "exit_code": None,
        }
        await service._pump(row)
        assert row["ready"].result() is True
        assert row["status"] == "exited"
        assert row["exit_code"] == 0

    asyncio.run(run())


@pytest.mark.parametrize(
    "bad_line",
    [
        b"[]\n",
        b'{"event":"output","text":123}\n',
    ],
)
def test_pump_marks_unknown_on_malformed_events_without_crashing(tmp_path, bad_line: bytes) -> None:
    service = _make_pump_service(tmp_path)

    async def run() -> None:
        loop = asyncio.get_running_loop()
        pending = loop.create_future()
        row = {
            "process": SimpleNamespace(stdout=_FakeStdout([bad_line])),
            "buffer": b"",
            "start": 0,
            "ready": loop.create_future(),
            "pending": {"req-1": pending},
            "status": "running",
            "exit_code": None,
        }
        await service._pump(row)
        assert row["status"] == "unknown"
        assert isinstance(row["ready"].exception(), TerminalError)
        assert isinstance(pending.exception(), TerminalError)

    asyncio.run(run())
