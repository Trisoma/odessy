"""Persistent sessions outlive a run but die when the credential rotates."""

from __future__ import annotations

import asyncio

import pytest
from mcp.server import MCPServer

from odessy.tools.external_tools import ServerConfig
from odessy.tools.mcp_client import ClientOptions
from odessy.tools.persistent_sessions import PersistentSessions


def _config(**overrides):
    values = dict(
        name="notes", transport="http", url="http://127.0.0.1:9/mcp",
        headers={"Authorization": "NOTES_TOKEN"}, session_mode="persistent", timeout=2,
    )
    values.update(overrides)
    return ServerConfig(**values)


def _connect_counter():
    server = MCPServer("fake")
    calls = []

    def search(q: str) -> str:
        calls.append(q)
        return q

    server.add_tool(search, name="search", structured_output=False)

    state = {"connections": 0}

    def connect():
        state["connections"] += 1
        return server

    return connect, state, calls


def test_session_survives_leaving_the_context() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        async with owner.session(config, connect, environ={"NOTES_TOKEN": "t1"}) as client:
            await client.list_tools()
        # A second "run": the context above has exited, but the owner still holds it.
        async with owner.session(config, connect, environ={"NOTES_TOKEN": "t1"}) as client:
            await client.list_tools()
        count = owner.active_sessions()
        await owner.shutdown()
        return count

    assert asyncio.run(scenario()) == 1
    assert state["connections"] == 1


def test_credential_rotation_discards_the_old_session() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        async with owner.session(config, connect, environ={"NOTES_TOKEN": "t1"}) as client:
            await client.list_tools()
        # Same connection settings, new credential value: must reconnect.
        async with owner.session(config, connect, environ={"NOTES_TOKEN": "t2"}) as client:
            await client.list_tools()
        count = owner.active_sessions()
        await owner.shutdown()
        return count

    assert asyncio.run(scenario()) == 1
    assert state["connections"] == 2


def test_a_call_uses_the_persistent_client() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        client = await owner.client(config, connect, environ={"NOTES_TOKEN": "t1"})
        await client.call_tool("search", {"q": "milk"})
        await owner.shutdown()

    asyncio.run(scenario())
    assert calls == ["milk"]


def test_revoke_clears_the_session() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        await owner.client(config, connect, environ={"NOTES_TOKEN": "t1"})
        assert owner.active_sessions() == 1
        await owner.revoke(config)
        assert owner.active_sessions() == 0
        await owner.shutdown()

    asyncio.run(scenario())


def test_shutdown_leaves_no_sessions() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        await owner.client(config, connect, environ={"NOTES_TOKEN": "t1"})
        assert owner.active_sessions() == 1
        await owner.shutdown()
        return owner.active_sessions()

    assert asyncio.run(scenario()) == 0


def test_options_reach_the_client() -> None:
    connect, state, calls = _connect_counter()
    config = _config()

    async def scenario():
        owner = PersistentSessions()
        client = await owner.client(
            config, connect, environ={"NOTES_TOKEN": "t1"},
            options=ClientOptions(mode="legacy"),
        )
        mode = client.mode
        await owner.shutdown()
        return mode

    assert asyncio.run(scenario()) == "legacy"


def test_credential_fingerprint_ignores_unlisted_and_never_leaks() -> None:
    from odessy.tools.mcp_client import credential_fingerprint

    config = _config()
    a = credential_fingerprint(config, {"NOTES_TOKEN": "secret-A", "OTHER": "noise"})
    b = credential_fingerprint(config, {"NOTES_TOKEN": "secret-A", "OTHER": "changed"})
    rotated = credential_fingerprint(config, {"NOTES_TOKEN": "secret-B"})
    assert a == b                    # unlisted variables are ignored
    assert a != rotated              # a rotation is detected
    assert "secret" not in a and len(a) == 64  # no plaintext, full digest

    no_creds = _config(headers={})
    assert credential_fingerprint(no_creds, {"A": "1"}) == credential_fingerprint(no_creds, {"A": "2"})


def test_namespaced_server_routes_persistent_mode_to_persistent_sessions(monkeypatch) -> None:
    from contextlib import asynccontextmanager

    import odessy.tools.mcp_client as factory
    from odessy.tools.external_tools import ExternalSessions, NamespacedServer
    from odessy.tools.persistent_sessions import current_persistent_sessions, persistent_sessions_scope

    opened: list[int] = []

    @asynccontextmanager
    async def fake_client(conn, options):
        opened.append(1)

        class _Client:
            async def list_tools(self):
                return []

        yield _Client()

    monkeypatch.setattr(factory, "build_client", fake_client)

    async def scenario():
        owner = PersistentSessions()
        persistent_cfg = _config(session_mode="persistent")
        stateless_cfg = _config(name="stateless_srv", session_mode="stateless")

        assert current_persistent_sessions() is None
        with persistent_sessions_scope(owner):
            assert current_persistent_sessions() is owner
            # Run 1
            async with ExternalSessions() as run1:
                await NamespacedServer(persistent_cfg, sessions=run1, environ={"NOTES_TOKEN": "t1"}).list_tools()
                await NamespacedServer(stateless_cfg, sessions=run1, environ={"NOTES_TOKEN": "t1"}).list_tools()
            # Run 2: persistent server reuses its session across runs; stateless opens a fresh one.
            async with ExternalSessions() as run2:
                await NamespacedServer(persistent_cfg, sessions=run2, environ={"NOTES_TOKEN": "t1"}).list_tools()
                await NamespacedServer(stateless_cfg, sessions=run2, environ={"NOTES_TOKEN": "t1"}).list_tools()
            assert owner.active_sessions() == 1
            await owner.revoke_all()
            assert owner.active_sessions() == 0
        assert current_persistent_sessions() is None
        await owner.shutdown()

    asyncio.run(scenario())
    # 1 connection for persistent_cfg (reused across both runs) + 2 connections for stateless_cfg.
    assert len(opened) == 3
