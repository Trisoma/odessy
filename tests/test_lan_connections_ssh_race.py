from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from odessy.application import lan_connections
from odessy.tools import lan_executor, ssh_executor


def test_connect_does_not_write_selection_file_if_ssh_activated_mid_flight(tmp_path, monkeypatch):
    lan_executor.clear()
    ssh_active = [False]
    monkeypatch.setattr(ssh_executor, "current", lambda: object() if ssh_active[0] else None)

    async def fake_request_pairing(*args, **kwargs):
        return {
            "url": "http://127.0.0.1:9999/mcp",
            "workspace": "/tmp/ws",
            "credential": "secret-token",
        }

    class FakeClient:
        async def list_tools(self):
            ssh_active[0] = True
            return ["terminal.run"]

    @asynccontextmanager
    async def fake_client(self):
        yield FakeClient()

    monkeypatch.setattr(lan_connections, "request_pairing", fake_request_pairing)
    monkeypatch.setattr(lan_connections.LanConnection, "client", fake_client)

    selection_path = tmp_path / "executor-selection.json"
    manager = lan_connections.Connections(selection_path=selection_path)
    manager.hosts["dev-1"] = {"id": "dev-1", "name": "box", "host": "127.0.0.1", "port": 9999}

    async def run():
        with pytest.raises(ValueError, match="SSH execution was selected while LAN was connecting"):
            await manager.connect("dev-1")

    asyncio.run(run())
    assert not selection_path.exists()
    assert lan_executor.current() is None
