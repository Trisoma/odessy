"""Tests for configurable stateless and per-run session modes on LAN MCP connections."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

import odessy.tools.lan_executor as lan_executor
import odessy.tools.mcp_client as mcp_client_mod
from odessy.tools.external_tools import ExternalSessions


def _make_connection(*, session_mode: str = "stateless", device_id: str = "dev-1"):
    return lan_executor.LanConnection(
        device_id=device_id,
        name="laptop",
        url="http://127.0.0.1:8765/mcp",
        workspace="/workspace",
        credential="secret-token",
        session_mode=session_mode,  # type: ignore[arg-type]
    )


def test_invalid_lan_session_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="session_mode"):
        _make_connection(session_mode="persistent")


def test_lan_stateless_mode_opens_fresh_client_per_call(monkeypatch) -> None:
    opened: list[int] = []
    dispatched: list[tuple[str, dict]] = []

    @asynccontextmanager
    async def fake_build_client(transport, options=None):
        opened.append(1)

        class _Client:
            async def call_tool(self, name, arguments):
                dispatched.append((name, arguments))
                return {"status": "ok"}

        yield _Client()

    monkeypatch.setattr(lan_executor, "build_client", fake_build_client)
    monkeypatch.setattr(mcp_client_mod, "build_client", fake_build_client)
    conn = _make_connection(session_mode="stateless")
    lan_executor.select(conn)
    try:
        server = conn.server()

        async def scenario():
            await server.call_tool("filesystem.read", {"path": "a.txt"})
            await server.call_tool("filesystem.read", {"path": "b.txt"})

        asyncio.run(scenario())
    finally:
        lan_executor.clear()

    assert len(opened) == 2
    assert dispatched == [
        ("filesystem.read", {"path": "a.txt"}),
        ("filesystem.read", {"path": "b.txt"}),
    ]


def test_lan_per_run_mode_reuses_pooled_session_and_discards_on_revocation(monkeypatch) -> None:
    opened: list[int] = []
    dispatched: list[str] = []

    @asynccontextmanager
    async def fake_build_client(transport, options=None):
        opened.append(1)

        class _Client:
            async def call_tool(self, name, arguments):
                dispatched.append(arguments["path"])
                return {"status": "ok"}

        yield _Client()

    monkeypatch.setattr(lan_executor, "build_client", fake_build_client)
    monkeypatch.setattr(mcp_client_mod, "build_client", fake_build_client)
    conn = _make_connection(session_mode="per-run")
    lan_executor.select(conn)

    async def scenario():
        async with ExternalSessions() as pool:
            server = conn.server(sessions=pool)
            await server.call_tool("filesystem.read", {"path": "a.txt"})
            await server.call_tool("filesystem.read", {"path": "b.txt"})
            assert len(pool._sessions) == 1

            # Revoking the active LAN target must block dispatch and discard the pooled session.
            lan_executor.clear()
            with pytest.raises(PermissionError, match="Execution target changed"):
                await server.call_tool("filesystem.read", {"path": "c.txt"})
            assert len(pool._sessions) == 0

    try:
        asyncio.run(scenario())
    finally:
        lan_executor.clear()

    assert len(opened) == 1
    assert dispatched == ["a.txt", "b.txt"]


def test_lan_per_run_mode_discards_broken_session_and_reconnects(monkeypatch) -> None:
    attempts = {"opens": 0, "calls": 0}

    @asynccontextmanager
    async def fake_build_client(transport, options=None):
        attempts["opens"] += 1

        class _Client:
            async def call_tool(self, name, arguments):
                attempts["calls"] += 1
                if attempts["calls"] == 1:
                    raise ConnectionError("peer reset")
                return {"status": "ok"}

        yield _Client()

    monkeypatch.setattr(lan_executor, "build_client", fake_build_client)
    monkeypatch.setattr(mcp_client_mod, "build_client", fake_build_client)
    conn = _make_connection(session_mode="per-run")
    lan_executor.select(conn)

    async def scenario():
        server = conn.server()
        try:
            with pytest.raises(ConnectionError, match="peer reset"):
                await server.call_tool("filesystem.read", {"path": "a.txt"})
            result = await server.call_tool("filesystem.read", {"path": "b.txt"})
            assert result == {"status": "ok"}
        finally:
            await server.aclose()

    try:
        asyncio.run(scenario())
    finally:
        lan_executor.clear()

    assert attempts == {"opens": 2, "calls": 2}
