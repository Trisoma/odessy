"""One place that decides how an MCP ``Client`` is constructed.

The SDK's ``Client`` carries two kinds of choice that used to be scattered across the
codebase: *transport* (what it connects to) and *protocol mode* (how it negotiates the
protocol version and whether it caches responses). Callers that only want a connection
should not each have to know the SDK's ``mode``/``cache``/``prior_discover`` spellings.

This module keeps the two decisions separate:

* a **session mode** is Odessy's answer to "does this connection survive across calls?" —
  it belongs to the Client management layer (``ExternalSessions``), not here;
* a **protocol mode** is the SDK's ``mode=`` — ``legacy`` forces the initialize handshake,
  ``auto`` discovers and falls back, a version string adopts that version directly.

The defaults here are byte-for-byte the behaviour of ``Client(server)`` before this module
existed, so adopting it changes nothing until a caller opts into a mode.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

#: Meaning "use the SDK's own default". A distinct object rather than ``None``, because
#: ``None`` is a meaningful choice for ``cache`` (it disables response caching).
_USE_SDK_DEFAULT = object()

#: How long a connection is kept. ``stateless`` opens a fresh one per call; ``per-run``
#: keeps it for the run's lifetime; ``persistent`` keeps it across runs (needs an owner
#: with a lifetime longer than one run — see ``ExternalSessions``).
SessionMode = Literal["stateless", "per-run", "persistent"]

#: The SDK's negotiation mode. ``legacy`` = initialize handshake, ``auto`` = discover
#: with fallback, a version string = adopt directly. The ``str`` arm is the SDK's own
#: forward-compatibility escape hatch.
ProtocolMode = Literal["legacy", "auto"] | str

DEFAULT_SESSION_MODE: SessionMode = "per-run"
DEFAULT_PROTOCOL_MODE: ProtocolMode = "auto"


@dataclass(frozen=True)
class ClientOptions:
    """Protocol-layer choices for one ``Client`` construction.

    Kept free of transport and of connection lifetime: passing the same options to a
    short-lived call and to a kept session is what makes the protocol layer indifferent
    to the session mode.
    """

    mode: ProtocolMode = DEFAULT_PROTOCOL_MODE
    #: A previously discovered result to reuse when ``mode`` pins a version. Ignored by
    #: ``legacy``; synthesized when ``mode`` pins a version without one.
    prior_discover: Any = None
    #: SDK ``CacheConfig``, or ``None`` to disable caching. The sentinel means "let the
    #: SDK decide" (currently an in-memory ``CacheConfig()``), which is the behaviour
    #: before this module existed.
    cache: Any = field(default=_USE_SDK_DEFAULT, repr=False)

    def sdk_kwargs(self) -> dict[str, Any]:
        """The kwargs to hand to ``mcp.Client(...)``.

        Only includes what the caller actually chose, so the SDK's own defaults stay in
        force for everything else. That is what preserves the old behaviour.
        """
        kwargs: dict[str, Any] = {"mode": self.mode}
        if self.prior_discover is not None:
            kwargs["prior_discover"] = self.prior_discover
        if self.cache is not _USE_SDK_DEFAULT:
            kwargs["cache"] = self.cache
        return kwargs


def build_client(server: Any, options: ClientOptions | None = None) -> Any:
    """Construct an ``mcp.Client`` for ``server`` with the given protocol options.

    ``server`` may be anything the SDK accepts (a URL, ``StdioServerParameters``, a
    ``Transport``, an in-process ``Server``/``MCPServer``). With no options this is exactly
    ``Client(server)``.
    """

    from mcp.client import Client

    options = options or ClientOptions()
    return Client(server, **options.sdk_kwargs())


def connection_fingerprint(config: Any) -> str:
    """A stable, secret-free identity for a server's connection settings.

    ``ExternalSessions`` used to key sessions by server name alone, so changing a
    server's command/URL/headers left a stale connection under the same key. The
    fingerprint is derived only from non-secret facts: header *names* and environment
    *variable names* are included, never their values.

    ``config`` is duck-typed (a ``ServerConfig``) to keep this module importable from
    ``external_tools`` without a cycle. The digest is truncated for readability in logs;
    it is a cache key, not a security token.
    """

    import hashlib

    material = {
        "name": config.name,
        "transport": config.transport,
        "url": config.url,
        "command": list(config.command),
        "env": list(config.env),
        "headers": sorted(config.headers),
        "timeout": config.timeout,
    }
    payload = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def credential_fingerprint(config: Any, environ: Any) -> str:
    """A digest of the *values* of the environment variables this server uses.

    Unlike ``connection_fingerprint`` this MUST NOT be logged or stored: it is derived
    from live credentials. It exists so a persistent session can be invalidated the
    moment the credential behind it changes — a connection authenticated with an old
    key must not keep serving calls after a rotation.

    Only the variable *names* declared by the config are read; an unlisted secret is
    never touched. Both HTTP header indirection (``headers``) and stdio ``env`` are
    covered.
    """

    import hashlib

    source = environ if environ is not None else __import__("os").environ
    names = sorted({*config.headers.values(), *config.env})
    material = [(name, source.get(name)) for name in names]
    payload = json.dumps(material, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
