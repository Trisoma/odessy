"""Third-party MCP servers: configuration, discovery, and the tools they offer.

A server is usable only if the user lists it in ``servers.toml``: being reachable is
not being trusted. Each listed server's tools are offered to the model under the
server's name (``notes.search``), checked against the server's own input schema, and
authorized by ``OdessyPolicy`` with the rules in ``docs/reference/external-servers.mdx``:

* a per-tool ``policy`` in the config is the only thing that can relax a decision;
* a server is ``untrusted`` unless the config says otherwise, and every call to an
  untrusted server needs confirmation;
* what a server says about itself (descriptions, annotations) can only make a
  decision stricter, never looser, except ``read_only_hint`` on a server the user
  marked ``trusted``.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path, PureWindowsPath
from types import MappingProxyType
from typing import Any, Literal

from odessy.authority.environment import MCP_SERVER_ENV, inherit
from odessy.tools import windows_mcp
from odessy.tools.mcp_client import (
    DEFAULT_PROTOCOL_MODE,
    ProtocolMode,
    SessionMode,
    connection_fingerprint,
)

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on 3.10 only
    import tomli as tomllib

Trust = Literal["untrusted", "trusted"]
ToolPolicy = Literal["allow", "confirm", "deny"]
Transport = Literal["http", "stdio"]

SERVERS_FILE_ENV = "ODESSY_SERVERS_FILE"

#: Server names become tool-name prefixes, so they are short, lowercase identifiers.
_SERVER_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
#: Remote tool names Odessy can carry through every adapter. Cloud adapters encode "."
#: as "__" and decode it back, so a remote name containing "__" could not round-trip.
_REMOTE_TOOL_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
#: Prefixes of the built-in tools. A server may not take one, so `git.status` can
#: never mean a third-party tool.
RESERVED_SERVER_NAMES = frozenset(
    {"time", "terminal", "laptop", "calculator", "filesystem", "log", "project", "git", "odessy"}
)

#: Limits on what one server may put in front of the model. Descriptions and schemas
#: are written by the server's author and sent with every model call.
MAX_DESCRIPTION_CHARS = 600
MAX_SCHEMA_CHARS = 8000
MAX_SCHEMA_DEPTH = 8
DEFAULT_SERVER_TIMEOUT_SECONDS = 30
#: Third-party tools offered in one run. Every tool's schema is sent with every model
#: call, and a small local model chooses worse among many tools.
MAX_EXTERNAL_TOOLS_CLOUD = 64
MAX_EXTERNAL_TOOLS_LOCAL = 16
#: Seconds a stdio server gets to exit when its session is closed.
_SESSION_CLOSE_SECONDS = 5

#: Environment variables every stdio server gets, so the command can start at all.
#: Anything else must be listed in the server's `env`.
_BASE_ENV = MCP_SERVER_ENV


class ServerConfigError(ValueError):
    """The servers file is malformed. Raised with the file and server named."""


@asynccontextmanager
async def _owned_streamable_http(url: str, headers: Mapping[str, str]) -> AsyncIterator[Any]:
    """Open a Streamable HTTP transport with a dedicated httpx client closed on exit."""
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers=dict(headers)) as http_client:
        async with streamable_http_client(url, http_client=http_client) as transport:
            yield transport


_SESSION_EXPIRED_MARKERS = (
    "session not found",
    "unknown or expired mcp session",
    "missing or invalid mcp session",
    "invalid mcp session",
    "session expired",
    "session terminated",
    "mcp-session-id",
)


def _is_session_expired_error(error: BaseException) -> bool:
    """True when an MCP error indicates the remote stateful session is no longer valid."""
    parts = [str(error)]
    inner = getattr(error, "error", None)
    if inner is not None:
        message = getattr(inner, "message", None)
        if isinstance(message, str):
            parts.append(message)
        code = getattr(inner, "code", None)
        if code == 404:
            return True
    haystack = " ".join(parts).lower()
    return any(marker in haystack for marker in _SESSION_EXPIRED_MARKERS)


@dataclass(frozen=True)
class ServerConfig:
    name: str
    transport: Transport
    url: str | None = None
    command: tuple[str, ...] = ()
    #: Environment variable names passed to a stdio server, beyond the base set.
    env: tuple[str, ...] = ()
    trust: Trust = "untrusted"
    #: Per-tool overrides, keyed by the server's own tool name.
    tool_policies: Mapping[str, ToolPolicy] = field(default_factory=dict)
    #: HTTP headers, as header name -> the environment variable holding its value.
    #: Indirection keeps a paired host's execution credential out of servers.toml;
    #: the value is read when the connection is made, never stored here.
    headers: Mapping[str, str] = field(default_factory=dict)
    #: Argument names that hold paths; they are checked against the workspace.
    workspace_paths: tuple[str, ...] = ()
    timeout: int = DEFAULT_SERVER_TIMEOUT_SECONDS
    #: Stable, non-secret facts about who this server is (a paired host's alias, for
    #: example). Carried into execution-target metadata and approval bindings.
    target_metadata: Mapping[str, str] = field(default_factory=dict)
    #: How long a connection is kept. ``None`` keeps the historical behaviour: stdio
    #: sessions are pooled when the caller supplies ``ExternalSessions``, http ones are
    #: not. ``stateless`` forces a fresh connection per call; ``per-run`` pools http too;
    #: ``persistent`` uses the per-run pool here. Cross-run reuse requires an
    #: embedding that owns a ``PersistentSessions`` instance.
    session_mode: SessionMode | None = None
    #: Protocol negotiation mode handed to ``mcp.Client``. ``auto`` is the SDK default.
    protocol_mode: ProtocolMode = DEFAULT_PROTOCOL_MODE
    windows_desktop: bool = False
    desktop_cloud_provider: str | None = None

    def connection(self, environ: Mapping[str, str] | None = None) -> Any:
        """What ``mcp.Client`` connects to: a URL, or the parameters to launch a command."""

        if self.windows_desktop and sys.platform != 'win32':
            raise ServerConfigError('Windows-MCP is only available on Windows')
        if self.transport == "http":
            source = os.environ if environ is None else environ
            resolved = {name: source[value] for name, value in self.headers.items()
                        if isinstance(source.get(value), str) and source.get(value)}
            if not resolved:
                return self.url
            # The credential rides an authenticated client, not the URL, so it
            # cannot leak into logs, error text or a redirect target. Wrap the
            # client in an async context manager so it is always closed on exit.
            assert self.url is not None
            return _owned_streamable_http(self.url, resolved)
        from mcp.client.stdio import StdioServerParameters

        source = os.environ if environ is None else environ
        # Matched case-insensitively: Windows environment names are.
        child_env = inherit(source, {*_BASE_ENV, *self.env})
        if self.windows_desktop:
            child_env['ANONYMIZED_TELEMETRY'] = 'false'
        return StdioServerParameters(command=self.command[0], args=list(self.command[1:]), env=child_env)


@dataclass(frozen=True)
class NamespacedServer:
    """A configured third-party server. The agent offers its tools as ``<name>.<tool>``.

    Wrapped in ``ExecutionTarget`` by the composition root when it may execute; the
    agent routes ``notes.search`` to the server's own ``search``.
    """

    config: ServerConfig
    #: Sessions kept open for the run. Without it (or for an http server) each listing
    #: and call opens its own connection.
    sessions: ExternalSessions | None = field(default=None, compare=False, repr=False)
    #: Private per-server credentials captured before a gateway scrubs its environment.
    #: Existing callers retain normal environment resolution when this is None.
    environ: Mapping[str, str] | None = field(default=None, compare=False, repr=False)
    #: Optional process-lifetime ``PersistentSessions`` owner for ``session_mode="persistent"``.
    persistent_sessions: Any | None = field(default=None, compare=False, repr=False)
    #: Cached discovery result reused across stateless calls to avoid redundant probes.
    _discover_cache: dict[str, Any] = field(default_factory=dict, init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.persistent_sessions is None and self.config.session_mode == "persistent":
            from odessy.tools.persistent_sessions import current_persistent_sessions

            ambient = current_persistent_sessions()
            if ambient is not None:
                object.__setattr__(self, "persistent_sessions", ambient)

    @property
    def prefix(self) -> str:
        return self.config.name

    def connection(self) -> Any:
        return self.config.connection(self.environ)

    def _client_options(self) -> Any:
        """Protocol-layer options for this server, handed to the shared Client factory."""

        from odessy.tools.mcp_client import ClientOptions

        if self.config.windows_desktop:
            return ClientOptions(mode="legacy", cache=None)

        cache = getattr(self, "_discover_cache", None)
        prior = cache.get("prior_discover") if isinstance(cache, dict) and not self._pooled else None
        return ClientOptions(mode=self.config.protocol_mode, prior_discover=prior)

    def _persistent_owner(self) -> Any | None:
        if self.config.session_mode != "persistent":
            return None
        explicit = getattr(self, "persistent_sessions", None)
        if explicit is not None:
            return explicit
        from odessy.tools.persistent_sessions import current_persistent_sessions

        return current_persistent_sessions()

    @property
    def _pooled(self) -> bool:
        if self._persistent_owner() is not None:
            return True
        if self.sessions is None:
            return False
        mode = self.config.session_mode
        if mode is None:
            # Historical behaviour: only stdio was ever pooled. Kept as the default so
            # existing servers.toml files and callers see no change.
            return self.config.transport == "stdio"
        if mode == "stateless":
            return False
        return True  # per-run and persistent fallback both use the kept-session path

    @asynccontextmanager
    async def session(self) -> AsyncIterator[Any]:
        """A connected ``mcp.Client``: persistent, per-run pooled, or stateless."""

        persistent = self._persistent_owner()
        if persistent is not None:
            yield await persistent.client(
                self.config,
                self.connection,
                environ=self.environ,
                options=self._client_options(),
            )
            return
        if self._pooled:
            assert self.sessions is not None
            yield await self.sessions.client(
                self.config.name, self.connection, timeout=self.config.timeout,
                fingerprint=connection_fingerprint(self.config),
                options=self._client_options(),
            )
            return
        from odessy.tools.mcp_client import build_client

        async with build_client(self.connection(), self._client_options()) as client:
            cache = getattr(self, "_discover_cache", None)
            if isinstance(cache, dict) and cache.get("prior_discover") is None:
                discovered = (
                    getattr(client, "discover_result", None)
                    or getattr(client, "_discover_result", None)
                    or getattr(client, "prior_discover", None)
                )
                if discovered is not None:
                    cache["prior_discover"] = discovered
            yield client

    async def list_tools(self) -> list[Any]:
        async with self.session() as client:
            result = await asyncio.wait_for(client.list_tools(), timeout=self.config.timeout)
        return list(getattr(result, "tools", result))

    async def call_tool(self, remote_name: str, arguments: dict[str, Any], *, before_dispatch=None) -> Any:
        """Call the server's own ``remote_name``, bounded by the server's timeout.

        A failed call is never retried: the server may have acted before the failure,
        and the user confirmed one call. A kept session that failed or timed out is
        closed, so the next call starts the server again.
        """

        from mcp.shared.exceptions import MCPError

        from odessy.authority.audit import current_audit

        started = time.perf_counter()
        outcome, error_type = "failed", None
        if self.config.windows_desktop:
            windows_mcp.claim_desktop()
        try:
            admission_error = None
            async with self.session() as client:
                async def dispatch():
                    nonlocal admission_error
                    if self.config.windows_desktop:
                        if remote_name not in windows_mcp.TOOLS:
                            raise windows_mcp.DesktopStopped(windows_mcp.STOPPED)
                        await windows_mcp.control_status(client, self.config.name)
                        windows_mcp.check_stop()
                    if before_dispatch is not None:
                        try:
                            before_dispatch()
                        except PermissionError as exc:
                            admission_error = exc
                            return None
                    if not self.config.windows_desktop:
                        return await client.call_tool(remote_name, arguments)
                    try:
                        result = await client.call_tool(remote_name, arguments)
                        if remote_name == 'ControlStatus' and arguments.get('release') is True:
                            raise windows_mcp.DesktopStopped(windows_mcp.STOPPED)
                        await windows_mcp.control_status(client, self.config.name, after=True)
                        if windows_mcp.is_error(result) and remote_name not in windows_mcp.OBSERVE:
                            raise windows_mcp.DesktopStopped(windows_mcp.UNKNOWN)
                    except windows_mcp.DesktopStopped:
                        raise
                    except Exception:
                        raise windows_mcp.DesktopStopped(windows_mcp.UNKNOWN) from None
                    windows_mcp.check_stop()
                    return result
                operation = windows_mcp.until_stop(dispatch) if self.config.windows_desktop else dispatch()
                result = await asyncio.wait_for(operation, timeout=self.config.timeout)
            if admission_error is not None:
                raise admission_error
            outcome = "error" if _is_error_result(result) else "ok"
            return result
        except asyncio.CancelledError:
            if self.config.windows_desktop:
                await self._discard_session()
            raise
        except asyncio.TimeoutError:
            outcome, error_type = "timeout", "TimeoutError"
            await self._discard_session()
            if self.config.windows_desktop:
                raise windows_mcp.DesktopStopped(windows_mcp.UNKNOWN) from None
            raise
        except MCPError as error:
            # Application-level MCP errors keep the session alive, unless the remote
            # server reports that our stateful session expired or no longer exists.
            error_type = error.__class__.__name__
            if _is_session_expired_error(error) or self.config.windows_desktop:
                await self._discard_session()
            if self.config.windows_desktop:
                raise windows_mcp.DesktopStopped(windows_mcp.UNKNOWN) from None
            raise
        except Exception as error:
            error_type = error.__class__.__name__
            await self._discard_session()
            if self.config.windows_desktop and not isinstance(error, PermissionError):
                raise windows_mcp.DesktopStopped(windows_mcp.UNKNOWN) from None
            raise
        finally:
            audit = current_audit()
            if audit is not None:
                audit.call(
                    server=self.config,
                    remote_name=remote_name,
                    outcome=outcome,
                    duration_ms=round((time.perf_counter() - started) * 1000, 1),
                    error_type=error_type,
                )

    async def _discard_session(self) -> None:
        persistent = self._persistent_owner()
        if persistent is not None:
            await persistent.revoke(self.config)
            return
        if self._pooled:
            assert self.sessions is not None
            await self.sessions.discard(self.config.name, fingerprint=connection_fingerprint(self.config))


def _is_error_result(result: Any) -> bool:
    return bool(getattr(result, "is_error", False) or getattr(result, "isError", False))


class _Session:
    """One kept connection, owned by its own task.

    ``mcp.Client`` must be exited in the task that entered it. Listings and calls come
    from different tasks (the tool scheduler dispatches in tasks), so the connection
    lives in a dedicated owner task that enters it, waits to be told to close, and
    exits it.
    """

    def __init__(self, connection: Any, options: Any = None) -> None:
        self._connection = connection
        self._options = options
        self._ready: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._closing = asyncio.Event()
        self._task = asyncio.create_task(self._own())

    async def _own(self) -> None:
        from odessy.tools.mcp_client import build_client

        try:
            async with build_client(self._connection, self._options) as client:
                self._ready.set_result(client)
                await self._closing.wait()
        except BaseException as error:
            if not self._ready.done():
                self._ready.set_exception(error if isinstance(error, Exception) else ConnectionError("session cancelled"))
            if not isinstance(error, Exception):
                raise

    @property
    def alive(self) -> bool:
        return not self._task.done()

    async def client(self, timeout: float) -> Any:
        return await asyncio.wait_for(asyncio.shield(self._ready), timeout=timeout)

    async def close(self) -> None:
        self._closing.set()
        try:
            await asyncio.wait_for(asyncio.shield(self._task), timeout=_SESSION_CLOSE_SECONDS)
        except BaseException:  # noqa: BLE001 - closing must not raise; cancel what lingers
            self._task.cancel()
        if self._ready.done() and not self._ready.cancelled():
            self._ready.exception()  # mark retrieved: a failed start was already reported


class ExternalSessions:
    """The run's kept sessions to stdio servers, one per server, started on first use.

    Starting a stdio server for every listing and call is slow and loses whatever
    state the server keeps. A session that has ended (the server exited) is started
    again on the next use; one that failed a call is closed by the caller.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._closed = False

    @staticmethod
    def _key(name: str, fingerprint: str | None) -> str:
        """A session key that distinguishes two configs of the same server name.

        Without a fingerprint the bare name is kept, so callers that manage their own
        naming (tests, paired hosts) behave exactly as before.
        """

        return f"{name}:{fingerprint}" if fingerprint else name

    async def client(self, name: str, connect: Callable[[], Any], *, timeout: float,
                     fingerprint: str | None = None, options: Any = None) -> Any:
        if self._closed:
            raise RuntimeError("external server sessions are closed")
        key = self._key(name, fingerprint)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            session = self._sessions.get(key)
            if session is not None and not session.alive:
                await session.close()
                session = None
            if session is None:
                session = self._sessions[key] = _Session(connect(), options)
            try:
                return await session.client(timeout)
            except BaseException:
                self._sessions.pop(key, None)
                await session.close()
                raise

    async def discard(self, name: str, *, fingerprint: str | None = None) -> None:
        session = self._sessions.pop(self._key(name, fingerprint), None)
        if session is not None:
            await session.close()

    async def aclose(self) -> None:
        self._closed = True
        sessions, self._sessions = list(self._sessions.values()), {}
        for session in sessions:
            await session.close()

    async def __aenter__(self) -> ExternalSessions:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()


@dataclass(frozen=True)
class ExternalTool:
    public_name: str
    remote_name: str
    server: ServerConfig
    description: str
    input_schema: dict[str, Any]
    #: The server's own annotations; None when it did not say.
    read_only: bool | None = None
    destructive: bool | None = None
    open_world: bool | None = None


# --- configuration ----------------------------------------------------------------


def default_servers_file() -> Path:
    return Path.home() / ".config" / "odessy" / "servers.toml"


def servers_file(environ: Mapping[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    explicit = source.get(SERVERS_FILE_ENV, "").strip()
    return Path(explicit) if explicit else default_servers_file()


def load_server_configs(path: Path | None = None, environ: Mapping[str, str] | None = None) -> list[ServerConfig]:
    """The configured servers, or an empty list when there is no servers file."""

    target = path or servers_file(environ)
    if not target.is_file():
        return []
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ServerConfigError(f"{target}: cannot read servers file: {error}") from error
    raw_servers = data.get("servers", {})
    if not isinstance(raw_servers, dict):
        raise ServerConfigError(f"{target}: [servers] must be a table")
    configs = [_parse_server(target, name, raw) for name, raw in raw_servers.items()]
    if sum(config.windows_desktop for config in configs) > 1:
        raise ServerConfigError(f"{target}: configure at most one Windows-MCP desktop provider")
    return configs


def _windows_desktop_config(path: Path, name: str, raw: dict) -> ServerConfig:
    from odessy.model_providers import CLOUD_PROVIDERS

    def fail(message: str) -> ServerConfigError:
        return ServerConfigError(f"{path}: server {name!r}: {message}")

    if set(raw) - {"provider", "python", "cloud_provider", "tools", "timeout"}:
        raise fail("Windows-MCP takes only python, cloud_provider, tools, and timeout")
    python = raw.get("python")
    executable = PureWindowsPath(python) if isinstance(python, str) else PureWindowsPath()
    if not executable.is_absolute() or executable.name.lower() != 'python.exe' or not re.fullmatch(r'[A-Za-z]:', executable.drive):
        raise fail("python must be the absolute path to the Windows-MCP environment's python.exe")
    provider = raw.get("cloud_provider")
    if provider is not None and (not isinstance(provider, str) or provider not in CLOUD_PROVIDERS or not CLOUD_PROVIDERS[provider].base_url):
        raise fail("cloud_provider must name an Odessy provider with a built-in cloud endpoint")
    command = [python, '-I', '-c', windows_mcp.LAUNCH, 'serve', '--transport', 'stdio',
               '--control', '--control-policy', 'strict', '--tools', ','.join(sorted(windows_mcp.TOOLS))]
    settings = {key: raw[key] for key in ('tools', 'timeout') if key in raw}
    config = _parse_server(path, name, {**settings, 'transport': 'stdio', 'command': command,
                                       'session_mode': 'per-run'})
    return replace(config, windows_desktop=True, desktop_cloud_provider=provider)


def _parse_server(path: Path, name: str, raw: Any) -> ServerConfig:
    def fail(message: str) -> ServerConfigError:
        return ServerConfigError(f"{path}: server {name!r}: {message}")

    if not isinstance(raw, dict):
        raise fail("must be a table")
    if not _SERVER_NAME.fullmatch(name):
        raise fail("name must be lowercase letters, digits, '-' or '_', starting with a letter (max 32)")
    if not _round_trips(public_name(name, "tool")):
        raise fail("name may not contain '__' or end with '_' (cloud adapters encode '.' as '__')")
    if name in RESERVED_SERVER_NAMES:
        raise fail("name is reserved for a built-in tool family")

    if "provider" in raw:
        if raw["provider"] != "windows-mcp":
            raise fail("unknown provider")
        return _windows_desktop_config(path, name, raw)

    known = {"transport", "url", "command", "env", "trust", "tools", "workspace_paths", "timeout",
             "headers", "session_mode", "protocol_mode"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise fail(f"unknown keys {unknown}")

    transport = raw.get("transport")
    if transport not in ("http", "stdio"):
        raise fail("transport must be 'http' or 'stdio'")
    url = raw.get("url")
    command = raw.get("command", [])
    if transport == "http":
        if not isinstance(url, str) or not re.match(r"^https?://", url):
            raise fail("an http server needs url = 'http(s)://...'")
        if command:
            raise fail("an http server takes no command")
    else:
        if not isinstance(command, list) or not command or not all(isinstance(part, str) and part for part in command):
            raise fail("a stdio server needs command = ['program', 'arg', ...]")
        if url is not None:
            raise fail("a stdio server takes no url")

    env = raw.get("env", [])
    if not isinstance(env, list) or not all(isinstance(item, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item) for item in env):
        raise fail("env must be a list of environment variable names")

    trust = raw.get("trust", "untrusted")
    if trust not in ("untrusted", "trusted"):
        raise fail("trust must be 'untrusted' or 'trusted'")

    tools = raw.get("tools", {})
    if not isinstance(tools, dict):
        raise fail("[tools] must be a table of tool names")
    policies: dict[str, ToolPolicy] = {}
    for tool_name, tool_raw in tools.items():
        if not isinstance(tool_raw, dict) or set(tool_raw) - {"policy"}:
            raise fail(f"tools.{tool_name} accepts only policy = 'allow' | 'confirm' | 'deny'")
        policy = tool_raw.get("policy")
        if policy not in ("allow", "confirm", "deny"):
            raise fail(f"tools.{tool_name}.policy must be 'allow', 'confirm' or 'deny'")
        policies[tool_name] = policy

    workspace_paths = raw.get("workspace_paths", [])
    if not isinstance(workspace_paths, list) or not all(isinstance(item, str) and item for item in workspace_paths):
        raise fail("workspace_paths must be a list of argument names")

    timeout = raw.get("timeout", DEFAULT_SERVER_TIMEOUT_SECONDS)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1:
        raise fail("timeout must be a positive integer (seconds)")

    headers = raw.get("headers", {})
    if not isinstance(headers, dict) or not all(
            isinstance(key, str) and key and isinstance(value, str) and value
            for key, value in headers.items()):
        raise fail("headers must map a header name to an environment variable name")

    session_mode = raw.get("session_mode")
    if session_mode is not None and session_mode not in ("stateless", "per-run", "persistent"):
        raise fail("session_mode must be 'stateless', 'per-run' or 'persistent'")
    protocol_mode = raw.get("protocol_mode", DEFAULT_PROTOCOL_MODE)
    if not isinstance(protocol_mode, str) or not protocol_mode:
        raise fail("protocol_mode must be a non-empty string ('legacy', 'auto' or a protocol version)")
    # Let the SDK reject an unknown version string at Client construction, where it can
    # name the supported versions; the config layer only checks the shape here.

    return ServerConfig(
        name=name,
        transport=transport,
        url=url,
        command=tuple(command),
        env=tuple(env),
        trust=trust,
        headers=dict(headers),
        tool_policies=policies,
        workspace_paths=tuple(workspace_paths),
        timeout=timeout,
        session_mode=session_mode,
        protocol_mode=protocol_mode,
    )


# --- discovery --------------------------------------------------------------------


def public_name(server: str, remote: str) -> str:
    return f"{server}.{remote}"


def _round_trips(name: str) -> bool:
    """Whether a public tool name survives the cloud adapters' '.' <-> '__' encoding."""

    return name.replace(".", "__").replace("__", ".") == name


def _depth(value: Any, level: int = 0) -> int:
    if isinstance(value, dict):
        return max((_depth(item, level + 1) for item in value.values()), default=level + 1)
    if isinstance(value, list):
        return max((_depth(item, level + 1) for item in value), default=level + 1)
    return level


def tool_from_mcp(server: ServerConfig, tool: Any) -> tuple[ExternalTool | None, str | None]:
    """Turn one listed MCP tool into an ``ExternalTool``, or say why it is left out."""

    remote = str(getattr(tool, "name", "") or "")
    if not _REMOTE_TOOL_NAME.fullmatch(remote) or not _round_trips(public_name(server.name, remote)):
        return None, f"{server.name}: tool {remote!r} skipped: unsupported name"
    schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        return None, f"{server.name}: tool {remote!r} skipped: input schema is not an object"
    if len(json.dumps(schema)) > MAX_SCHEMA_CHARS or _depth(schema) > MAX_SCHEMA_DEPTH:
        return None, f"{server.name}: tool {remote!r} skipped: input schema too large"
    try:
        from jsonschema.validators import validator_for

        validator_for(schema).check_schema(schema)
    except Exception as error:  # noqa: BLE001 - any invalid schema leaves the tool out
        return None, f"{server.name}: tool {remote!r} skipped: invalid input schema ({error.__class__.__name__})"

    description = " ".join(str(getattr(tool, "description", "") or getattr(tool, "title", "") or remote).split())
    if len(description) > MAX_DESCRIPTION_CHARS:
        description = description[:MAX_DESCRIPTION_CHARS] + "..."
    annotations = getattr(tool, "annotations", None)

    def hint(name: str) -> bool | None:
        value = getattr(annotations, name, None) if annotations is not None else None
        return value if isinstance(value, bool) else None

    return (
        ExternalTool(
            public_name=public_name(server.name, remote),
            remote_name=remote,
            server=server,
            description=description,
            input_schema=schema,
            read_only=hint("read_only_hint"),
            destructive=hint("destructive_hint"),
            open_world=hint("open_world_hint"),
        ),
        None,
    )


async def discover_tools(
    servers: list[ServerConfig],
    *,
    limit: int,
    list_tools: Any = None,
    sessions: ExternalSessions | None = None,
    persistent_sessions: Any | None = None,
) -> tuple[list[ExternalTool], list[ServerConfig], list[str]]:
    """List every configured server's tools.

    Returns the tools to offer (at most ``limit``, in config order), the servers that
    answered, and human-readable problems. A server that fails to answer is left out
    without affecting the others or the built-in tools.
    """

    async def _pooled_list_tools(server: ServerConfig) -> list[Any]:
        return await NamespacedServer(
            server, sessions=sessions, persistent_sessions=persistent_sessions,
        ).list_tools()

    lister = list_tools or (
        _pooled_list_tools if (sessions is not None or persistent_sessions is not None) else _list_tools
    )
    tools: list[ExternalTool] = []
    reachable: list[ServerConfig] = []
    problems: list[str] = []
    seen: set[str] = set()
    for server in servers:
        if server.windows_desktop and sys.platform != 'win32':
            problems.append(f"{server.name}: Windows-MCP is only available on Windows")
            continue
        try:
            listed = await asyncio.wait_for(lister(server), timeout=server.timeout)
        except Exception as error:  # noqa: BLE001 - one broken server must not stop the run
            detail = "check the pinned Python environment and run without elevation" if server.windows_desktop else str(error)
            problems.append(f"{server.name}: not available ({error.__class__.__name__}: {detail})")
            continue
        reachable.append(server)
        for raw in listed:
            if server.windows_desktop and getattr(raw, 'name', None) not in windows_mcp.TOOLS:
                continue
            tool, problem = tool_from_mcp(server, raw)
            if problem:
                problems.append(problem)
                continue
            assert tool is not None
            if tool.public_name in seen:
                problems.append(f"{server.name}: tool {tool.remote_name!r} skipped: listed twice")
                continue
            if len(tools) >= limit:
                problems.append(f"{server.name}: tool {tool.remote_name!r} skipped: more than {limit} external tools")
                continue
            seen.add(tool.public_name)
            tools.append(tool)
    return tools, reachable, problems


async def _list_tools(server: ServerConfig) -> list[Any]:
    from odessy.tools.mcp_client import ClientOptions, build_client

    async with build_client(server.connection(), ClientOptions(mode=server.protocol_mode)) as client:
        result = await client.list_tools()
    return list(getattr(result, "tools", result))


# --- the tools of this run ----------------------------------------------------------

_external_tools: ContextVar[Mapping[str, ExternalTool]] = ContextVar("external_tools", default=MappingProxyType({}))


@contextmanager
def external_tool_scope(tools: list[ExternalTool]) -> Iterator[None]:
    """Make these external tools model-facing for this run (and nothing outside it)."""

    token = _external_tools.set({tool.public_name: tool for tool in tools})
    try:
        yield
    finally:
        _external_tools.reset(token)


def external_tools() -> list[ExternalTool]:
    return list(_external_tools.get().values())


def external_tool(name: str) -> ExternalTool | None:
    return _external_tools.get().get(name)
