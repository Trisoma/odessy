"""A session owner that outlives a single run.

``ExternalSessions`` is deliberately scoped to one run: the composition root opens it
with ``async with`` and closes every connection when the run ends. That is the right
default — a connection must not silently survive the turn that authorized it.

Some deployments need a longer-lived connection (an expensive server to start, a
server whose state is meant to be shared). ``PersistentSessions`` is the explicit opt-in
for those. It is **not** wired into the CLI or the API composition root by default;
a caller that wants it owns the object and calls ``shutdown()`` when the process ends.

Safety boundary: a persistent session is keyed by both its connection settings and a
digest of the credential values behind them. If a credential rotates, the next lookup
sees a different digest and discards the old connection rather than serving calls with
a stale identity. The digest is computed in memory and never logged. The per-call
``preflight()`` a paired host already performs still runs on every dispatch, so
revocation is enforced independently of connection reuse.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any

from odessy.tools.external_tools import ExternalSessions
from odessy.tools.mcp_client import (
    ClientOptions,
    connection_fingerprint,
    credential_fingerprint,
)


async def _close_all(sessions: list[Any]) -> None:
    """Close every session even if an earlier close raises; re-raise the first error."""

    first_error: Exception | None = None
    for session in sessions:
        try:
            await session.close()
        except Exception as exc:  # noqa: BLE001
            if first_error is None:
                first_error = exc
    if first_error is not None:
        raise first_error


class PersistentSessions:
    """A process-lifetime owner of kept MCP sessions.

    Not thread-safe and not process-safe: it is owned by the asyncio loop that creates
    it, the same constraint ``ExternalSessions`` has. Creating one per long-lived
    process/service is the intended shape.
    """

    def __init__(self) -> None:
        self._sessions = ExternalSessions()
        self._credential_by_key: dict[str, str] = {}

    async def client(
        self,
        config: Any,
        connect: Callable[[], Any],
        *,
        environ: Mapping[str, str] | None = None,
        options: ClientOptions | None = None,
    ) -> Any:
        """Return a connected client, reusing one only while its credential still holds.

        ``config`` is duck-typed (a ``ServerConfig``). ``connect`` builds the transport;
        it is called only when a new connection is actually needed.
        """

        conn_fp = connection_fingerprint(config)
        cred_fp = credential_fingerprint(config, environ)
        base_key = f"{config.name}:{conn_fp}"

        previous = self._credential_by_key.get(base_key)
        if previous is not None and previous != cred_fp:
            # The credential rotated. Drop every session for this connection setting,
            # including any older generation, before opening a new one.
            await self._sessions.discard(config.name, fingerprint=f"{conn_fp}:{previous}")
            await self._sessions.discard(config.name, fingerprint=f"{conn_fp}:{cred_fp}")

        self._credential_by_key[base_key] = cred_fp
        return await self._sessions.client(
            config.name,
            connect,
            timeout=config.timeout,
            fingerprint=f"{conn_fp}:{cred_fp}",
            options=options,
        )

    @asynccontextmanager
    async def session(
        self,
        config: Any,
        connect: Callable[[], Any],
        *,
        environ: Mapping[str, str] | None = None,
        options: ClientOptions | None = None,
    ) -> AsyncIterator[Any]:
        """Yield a persistent client (kept after the context exits, unlike run sessions)."""

        yield await self.client(config, connect, environ=environ, options=options)

    async def revoke(self, config: Any) -> None:
        """Forget this server's sessions now (e.g. after an authorization change)."""

        conn_fp = connection_fingerprint(config)
        base_key = f"{config.name}:{conn_fp}"
        self._credential_by_key.pop(base_key, None)
        prefix = f"{base_key}:"
        matching_keys = [
            key for key in list(self._sessions._sessions.keys())
            if key == base_key or key.startswith(prefix)
        ]
        sessions = [
            session for key in matching_keys
            if (session := self._sessions._sessions.pop(key, None)) is not None
        ]
        await _close_all(sessions)

    async def revoke_all(self) -> None:
        """Close all currently kept sessions while keeping this owner open for future calls."""

        self._credential_by_key.clear()
        sessions = list(self._sessions._sessions.values())
        self._sessions._sessions.clear()
        await _close_all(sessions)

    def active_sessions(self) -> int:
        """How many live sessions this owner holds. Diagnostics only."""

        return len(self._sessions._sessions)

    async def shutdown(self) -> None:
        """Close every session. Call once when the owning process stops."""

        self._credential_by_key.clear()
        await self._sessions.aclose()

    async def __aenter__(self) -> PersistentSessions:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.shutdown()


_persistent_sessions: ContextVar[PersistentSessions | None] = ContextVar(
    "odessy_persistent_sessions", default=None,
)


def current_persistent_sessions() -> PersistentSessions | None:
    """The ambient process-scoped ``PersistentSessions`` owner, if one is active."""

    return _persistent_sessions.get()


@contextmanager
def persistent_sessions_scope(owner: PersistentSessions | None) -> Iterator[None]:
    """Bind a ``PersistentSessions`` owner for nested session construction."""

    token = _persistent_sessions.set(owner)
    try:
        yield
    finally:
        _persistent_sessions.reset(token)


__all__ = [
    "PersistentSessions",
    "current_persistent_sessions",
    "persistent_sessions_scope",
]
