"""Memory-only, explicitly selected trusted-LAN execution target."""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from odessy.tools.mcp_client import (
    DEFAULT_PROTOCOL_MODE,
    ClientOptions,
    ProtocolMode,
    SessionMode,
    build_client,
)

_active = None
_ALLOWED_LAN_SESSION_MODES = frozenset({"stateless", "per-run"})


def current():
    return _active


def select(connection):
    global _active
    _active = connection


def clear():
    global _active
    _active = None


@dataclass(frozen=True)
class LanConnection:
    device_id: str
    name: str
    url: str
    workspace: str
    credential: str = field(repr=False)
    tools: tuple = field(default=(), repr=False, compare=False)
    session_mode: SessionMode = "stateless"
    protocol_mode: ProtocolMode = DEFAULT_PROTOCOL_MODE

    def __post_init__(self):
        if self.session_mode not in _ALLOWED_LAN_SESSION_MODES:
            raise ValueError(
                f"LanConnection session_mode must be 'stateless' or 'per-run', got {self.session_mode!r}"
            )

    def headers(self):
        return {'Authorization': 'Bearer ' + self.credential}

    def public(self):
        return {
            'id': self.device_id,
            'name': self.name,
            'url': self.url,
            'workspace': self.workspace,
            'session_mode': self.session_mode,
        }

    def server(self, *, sessions=None):
        return LanServer(self, sessions=sessions)

    def client_options(self) -> ClientOptions:
        return ClientOptions(mode=self.protocol_mode)

    @asynccontextmanager
    async def transport(self):
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        async with httpx2.AsyncClient(
            headers=self.headers(), follow_redirects=False, timeout=15, trust_env=False
        ) as http:
            async with streamable_http_client(self.url, http_client=http) as channel:
                yield channel

    @asynccontextmanager
    async def client(self):
        async with build_client(self.transport(), self.client_options()) as client:
            yield client


class LanServer:
    prefix = ''

    def __init__(self, connection: LanConnection, *, sessions=None):
        self.connection = connection
        self._sessions = sessions
        self._owned_sessions = None
        self._session_fingerprint = f"lan:{connection.device_id}:{id(connection)}"
        self.config = SimpleNamespace(name=connection.name, target_metadata={
            'device_id': connection.device_id, 'endpoint': connection.url,
            'workspace': connection.workspace, 'connection_id': str(id(connection))})

    def _check(self):
        if current() is not self.connection:
            raise PermissionError('Execution target changed. Reconnect and review the action again.')

    def _pool(self):
        if self.connection.session_mode != "per-run":
            return None
        if self._sessions is not None:
            return self._sessions
        if self._owned_sessions is None:
            from odessy.tools.external_tools import ExternalSessions
            self._owned_sessions = ExternalSessions()
        return self._owned_sessions

    async def _discard_pooled(self) -> None:
        pool = self._sessions if self._sessions is not None else self._owned_sessions
        if pool is not None:
            await pool.discard(self.connection.name, fingerprint=self._session_fingerprint)

    async def aclose(self) -> None:
        if self._owned_sessions is not None:
            pool, self._owned_sessions = self._owned_sessions, None
            await pool.aclose()
        elif self._sessions is not None:
            await self._sessions.discard(self.connection.name, fingerprint=self._session_fingerprint)

    async def list_tools(self):
        # The Connect operation already authenticated and fetched these schemas.
        # Never put a remote network round-trip on chat/session admission.
        if current() is not self.connection:
            return []
        return list(self.connection.tools)

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        try:
            self._check()
        except PermissionError:
            await self._discard_pooled()
            raise
        pool = self._pool()
        if pool is None:
            async with self.connection.client() as client:
                self._check()
                if before_dispatch:
                    before_dispatch()
                return await client.call_tool(name, dict(arguments))
        try:
            client = await pool.client(
                self.connection.name,
                self.connection.transport,
                timeout=15,
                fingerprint=self._session_fingerprint,
                options=self.connection.client_options(),
            )
            self._check()
            if before_dispatch:
                before_dispatch()
            return await client.call_tool(name, dict(arguments))
        except PermissionError:
            await self._discard_pooled()
            raise
        except Exception:
            await self._discard_pooled()
            raise


class OptionalExecutionServer:
    """Cache a configured remote's schemas; dispatch stays bound to that remote."""
    def __init__(self, server, *, local=False):
        self.server = server
        self.local = local
        self.prefix = getattr(server, 'prefix', '')
        self.config = getattr(server, 'config', None)
        self.tools = []

    async def discover(self):
        if callable(getattr(self.server, 'list_tools', None)):
            result = await self.server.list_tools()
        else:
            async with build_client(self.server) as client:
                result = await client.list_tools()
        self.tools = list(getattr(result, 'tools', result))

    async def list_tools(self):
        return self.tools

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        if callable(getattr(self.server, 'call_tool', None)):
            return await self.server.call_tool(name, arguments, before_dispatch=before_dispatch)
        async with build_client(self.server) as client:
            if before_dispatch:
                before_dispatch()
            return await client.call_tool(name, dict(arguments))

    def __getattr__(self, name):
        return getattr(self.server, name)
