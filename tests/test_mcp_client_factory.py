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


def test_fingerprint_uses_header_names_not_values() -> None:
    # The fingerprint must be safe to log: a credential's *name* is a fact, its value is not.
    a = ServerConfig(name="n", transport="http", url="http://x/mcp", headers={"Authorization": "TOKEN_A"})
    b = ServerConfig(name="n", transport="http", url="http://x/mcp", headers={"Authorization": "TOKEN_B"})
    assert connection_fingerprint(a) == connection_fingerprint(b)
