"""Regression tests for LocalTerminalService init metadata and _pump event guards."""
from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from odessy.application.terminals.service import LocalTerminalService, TerminalError


def _make_service(tmp_path):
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
    service = _make_service(tmp_path)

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
    service = _make_service(tmp_path)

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
