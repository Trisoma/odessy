"""The unified MCP Client factory: defaults stay the SDK's, options pass through."""

from __future__ import annotations

from odessy.tools.external_tools import ServerConfig
from odessy.tools.mcp_client import (
    ClientOptions,
    build_client,
    connection_fingerprint,
)


def test_default_options_match_the_sdk_default() -> None:
    # 'auto' is the SDK's own default, so an option-free construction is byte-for-byte
    # the pre-factory behaviour even though we state it explicitly.
    assert ClientOptions().sdk_kwargs() == {"mode": "auto"}


def test_a_protocol_mode_is_passed_through() -> None:
    assert ClientOptions(mode="legacy").sdk_kwargs() == {"mode": "legacy"}
    assert ClientOptions(mode="2026-07-28").sdk_kwargs() == {"mode": "2026-07-28"}


def test_disabling_the_cache_is_passed_through() -> None:
    kwargs = ClientOptions(cache=None).sdk_kwargs()
    assert kwargs["cache"] is None


def test_a_custom_cache_is_passed_through() -> None:
    from mcp.client.caching import CacheConfig

    cache = CacheConfig()
    assert ClientOptions(cache=cache).sdk_kwargs()["cache"] is cache


def test_prior_discover_is_passed_through() -> None:
    sentinel = object()
    assert ClientOptions(prior_discover=sentinel).sdk_kwargs()["prior_discover"] is sentinel


def test_build_client_produces_a_sdk_client_with_the_chosen_mode() -> None:
    client = build_client("http://127.0.0.1:9/mcp", ClientOptions(mode="legacy"))
    assert type(client).__name__ == "Client"
    assert client.mode == "legacy"


def test_fingerprint_is_stable_for_the_same_config() -> None:
    config = ServerConfig(name="notes", transport="stdio", command=("python", "server.py"))
    assert connection_fingerprint(config) == connection_fingerprint(config)


def test_fingerprint_changes_when_the_connection_changes() -> None:
    base = ServerConfig(name="notes", transport="stdio", command=("python", "a.py"))
    other = ServerConfig(name="notes", transport="stdio", command=("python", "b.py"))
    assert connection_fingerprint(base) != connection_fingerprint(other)


def test_changing_a_header_variable_changes_the_connection_key(monkeypatch) -> None:
    a = ServerConfig(name="n", transport="http", url="http://x/mcp", headers={"Authorization": "TOKEN_A"})
    b = ServerConfig(name="n", transport="http", url="http://x/mcp", headers={"Authorization": "TOKEN_B"})
    original = connection_fingerprint(a)
    assert original != connection_fingerprint(b)
    monkeypatch.setenv("TOKEN_A", "changed test value")
    assert connection_fingerprint(a) == original


def test_pool_opens_a_new_client_when_protocol_mode_changes() -> None:
    import asyncio
    from dataclasses import replace

    from mcp.server import MCPServer
    from odessy.tools.external_tools import ExternalSessions, NamespacedServer

    class InMemoryServer(NamespacedServer):
        def connection(self):
            return MCPServer("fixture")

    async def run():
        config = ServerConfig(name="n", transport="stdio", command=("unused",))
        async with ExternalSessions() as pool:
            async with InMemoryServer(config, sessions=pool).session() as first:
                assert first.mode == "auto"
            legacy = replace(config, protocol_mode="legacy")
            async with InMemoryServer(legacy, sessions=pool).session() as second:
                assert second is not first
                assert second.mode == "legacy"

    asyncio.run(run())


def _server_file(tmp_path, body: str):
    path = tmp_path / "servers.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_session_mode_is_parsed(tmp_path) -> None:
    from odessy.tools.external_tools import load_server_configs

    path = _server_file(tmp_path, '''
[servers.notes]
transport = "stdio"
command = ["python", "server.py"]
session_mode = "stateless"
''')
    config = load_server_configs(path)[0]
    assert config.session_mode == "stateless"


def test_protocol_mode_is_parsed(tmp_path) -> None:
    from odessy.tools.external_tools import load_server_configs

    path = _server_file(tmp_path, '''
[servers.notes]
transport = "stdio"
command = ["python", "server.py"]
protocol_mode = "legacy"
''')
    config = load_server_configs(path)[0]
    assert config.protocol_mode == "legacy"


def test_modes_default_to_none_and_auto(tmp_path) -> None:
    from odessy.tools.external_tools import load_server_configs

    path = _server_file(tmp_path, '''
[servers.notes]
transport = "stdio"
command = ["python", "server.py"]
''')
    config = load_server_configs(path)[0]
    assert config.session_mode is None
    assert config.protocol_mode == "auto"


def test_an_invalid_session_mode_is_rejected(tmp_path) -> None:
    from odessy.tools.external_tools import ServerConfigError, load_server_configs

    path = _server_file(tmp_path, '''
[servers.notes]
transport = "stdio"
command = ["python", "server.py"]
session_mode = "forever"
''')
    import pytest
    with pytest.raises(ServerConfigError, match="session_mode"):
        load_server_configs(path)


def test_explicit_http_per_run_is_pooled_but_default_is_not(tmp_path) -> None:
    from odessy.tools.external_tools import NamespacedServer

    base = ServerConfig(name="notes", transport="http", url="http://127.0.0.1:9/mcp")
    assert NamespacedServer(base, sessions=object())._pooled is False
    pooled = ServerConfig(name="notes", transport="http", url="http://127.0.0.1:9/mcp", session_mode="per-run")
    assert NamespacedServer(pooled, sessions=object())._pooled is True
    stateless = ServerConfig(name="notes", transport="stdio", command=("python", "s.py"), session_mode="stateless")
    assert NamespacedServer(stateless, sessions=object())._pooled is False


def test_sessions_key_includes_the_fingerprint() -> None:
    from odessy.tools.external_tools import ExternalSessions

    assert ExternalSessions._key("notes", "abc") == "notes:abc"
    assert ExternalSessions._key("notes", None) == "notes"


def test_http_per_run_is_kept_across_list_and_call() -> None:
    import asyncio

    from mcp.server import MCPServer
    from odessy.tools.external_tools import ExternalSessions, NamespacedServer

    calls: list[str] = []

    def make_server() -> MCPServer:
        server = MCPServer("fake")

        def search(q: str) -> str:
            calls.append(f"search:{q}")
            return q

        def delete_note(title: str) -> str:
            calls.append(f"delete:{title}")
            return "deleted"

        server.add_tool(search, name="search", structured_output=False)
        server.add_tool(delete_note, name="delete_note", structured_output=False)
        return server

    class Counted(NamespacedServer):
        def __init__(self, config, sessions):
            object.__setattr__(self, "config", config)
            object.__setattr__(self, "sessions", sessions)
            object.__setattr__(self, "_server", make_server())
            object.__setattr__(self, "connections", [])

        def connection(self):
            self.connections.append(1)
            return self._server

    async def scenario():
        config = ServerConfig(
            name="notes", transport="http", url="http://127.0.0.1:9/mcp",
            session_mode="per-run", timeout=2,
        )
        async with ExternalSessions() as sessions:
            server = Counted(config, sessions)
            await server.list_tools()
            await server.call_tool("search", {"q": "milk"})
            await server.call_tool("search", {"q": "eggs"})
        return len(server.connections), calls

    import pytest
    pytest.importorskip("anyio")
    connections, dispatched = asyncio.run(scenario())
    assert connections == 1
    assert dispatched == ["search:milk", "search:eggs"]


def test_http_stateless_connects_per_call() -> None:
    import asyncio

    from mcp.server import MCPServer
    from odessy.tools.external_tools import ExternalSessions, NamespacedServer

    class Counted(NamespacedServer):
        def __init__(self, config, sessions):
            object.__setattr__(self, "config", config)
            object.__setattr__(self, "sessions", sessions)
            object.__setattr__(self, "_server", MCPServer("fake"))
            object.__setattr__(self, "connections", [])

        def connection(self):
            self.connections.append(1)
            return self._server

    async def scenario():
        config = ServerConfig(
            name="notes", transport="http", url="http://127.0.0.1:9/mcp",
            session_mode="stateless", timeout=2,
        )
        async with ExternalSessions() as sessions:
            server = Counted(config, sessions)
            await server.list_tools()
            await server.call_tool("search", {"q": "milk"})
        return len(server.connections)

    connections = asyncio.run(scenario())
    assert connections == 2



def test_list_tools_passes_the_configured_protocol_mode(monkeypatch) -> None:
    """The protocol mode configured on a server reaches the factory at discovery time."""

    import asyncio

    from mcp.server import MCPServer

    import odessy.tools.mcp_client as factory
    from odessy.tools import external_tools

    seen: dict[str, object] = {}

    real_build = factory.build_client

    def capture(srv, options):
        seen["options"] = options
        return real_build(srv, options)

    monkeypatch.setattr(factory, "build_client", capture)
    monkeypatch.setattr(ServerConfig, "connection", lambda self, environ=None: MCPServer("fake"))

    server = ServerConfig(
        name="notes", transport="stdio", command=("python", "s.py"),
        protocol_mode="legacy", timeout=2,
    )
    asyncio.run(external_tools._list_tools(server))

    options = seen.get("options")
    assert options is not None and getattr(options, "mode", None) == "legacy"
