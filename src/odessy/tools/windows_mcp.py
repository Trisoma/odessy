"""Bind the optional Windows-MCP subprocess to a native Odessy turn."""
from __future__ import annotations

import asyncio
import json
from base64 import b64decode
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from ipaddress import ip_address
from threading import Lock
from urllib.parse import urlsplit

from odessy.devices.photos import ModelPhoto

VERSION = '0.9.1'
TOOLS = frozenset({
    'App', 'Click', 'Clipboard', 'ControlStatus', 'DisplayInventory', 'Move', 'MultiEdit',
    'MultiSelect', 'Notification', 'Screenshot', 'Scroll', 'Shortcut', 'Snapshot', 'Type',
    'Wait', 'WaitFor',
})
OBSERVE = frozenset({'Snapshot', 'Screenshot', 'DisplayInventory', 'ControlStatus'})
STOPPED = 'Windows desktop control is no longer available. Start a new turn when ready.'
UNKNOWN = 'Windows desktop action may have run. Check the desktop before starting a new turn.'
# Use the pinned package entry point, not a copied implementation. Refuse to start from an
# elevated parent rather than silently inheriting its token.
LAUNCH = (
    'import ctypes, runpy, sys; from importlib.metadata import version; '
    'sys.exit("Windows-MCP requires pinned CPython 3.14+ and a non-elevated user") '
    f'if not (sys.version_info >= (3, 14) and version("windows-mcp") == {VERSION!r} '
    'and not ctypes.windll.shell32.IsUserAnAdmin()) else '
    'runpy.run_module("windows_mcp", run_name="__main__")'
)


class DesktopStopped(PermissionError):
    """Stop this desktop turn, including undispatched calls in the current batch."""


class DesktopBusy(DesktopStopped):
    """Another native turn owns the desktop; leave its transport alone."""


@dataclass
class _Turn:
    frames: dict[int, _Frame] = field(default_factory=dict)
    generation: dict[str, int] = field(default_factory=dict)
    clients: dict[str, object] = field(default_factory=dict)
    stop: asyncio.Event | None = None
    model_cleanup: dict[int, Callable[[], None]] = field(default_factory=dict)


@dataclass(frozen=True)
class _Frame:
    name: str
    data: dict
    photos: tuple[ModelPhoto, ...]
    provider: str | None


_turn: ContextVar[_Turn | None] = ContextVar('windows_desktop_turn', default=None)
_owner: _Turn | None = None
_owner_lock = Lock()


def claim_desktop() -> None:
    global _owner
    turn = _turn.get()
    if turn is None:
        raise DesktopBusy('Start a native Odessy turn before using Windows-MCP.')
    with _owner_lock:
        if _owner is not None and _owner is not turn:
            raise DesktopBusy('Another Odessy turn is using this Windows desktop.')
        _owner = turn


@asynccontextmanager
async def desktop_turn(stop=None):
    global _owner
    turn = _Turn(stop=stop)
    token = _turn.set(turn)
    try:
        yield
    finally:
        _turn.reset(token)
        turn.frames.clear()
        try:
            for cleanup in turn.model_cleanup.values():
                cleanup()
            for client in turn.clients.values():
                with suppress(Exception):
                    await asyncio.wait_for(client.call_tool('ControlStatus', {'release': True}), timeout=1)
        finally:
            turn.clients.clear()
            turn.model_cleanup.clear()
            with _owner_lock:
                if _owner is turn:
                    _owner = None


def desktop_active() -> bool:
    turn = _turn.get()
    return bool(turn and turn.frames)


def cleanup_model_at_turn_end(model, callback) -> None:
    turn = _turn.get()
    if turn is not None:
        turn.model_cleanup[id(model)] = callback


def check_stop() -> None:
    turn = _turn.get()
    if turn is not None and turn.stop is not None and turn.stop.is_set():
        raise DesktopStopped('Stopped. No further desktop tools were dispatched.')


async def until_stop(call):
    """Cancel the client wait on Stop; the remote action's outcome can be unknown."""
    turn = _turn.get()
    stop = turn.stop if turn is not None else None
    check_stop()
    if stop is None:
        return await call()
    active = asyncio.create_task(call())
    watcher = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait((active, watcher), return_when=asyncio.FIRST_COMPLETED)
        if stop.is_set():
            raise DesktopStopped(UNKNOWN)
        return active.result()
    finally:
        for task in (active, watcher):
            if not task.done():
                task.cancel()
        await asyncio.gather(active, watcher, return_exceptions=True)


def structured(result):
    return getattr(result, 'structured_content', getattr(result, 'structuredContent', None))


def is_error(result) -> bool:
    return bool(getattr(result, 'is_error', getattr(result, 'isError', False)))


async def control_status(client, name: str, *, after: bool = False) -> None:
    check_stop()
    turn = _turn.get()
    if turn is not None and turn.clients.setdefault(name, client) is not client:
        raise DesktopStopped(UNKNOWN)
    result = await client.call_tool('ControlStatus', {})
    status = structured(result)
    if not isinstance(status, dict):
        # Some SDK modes expose the upstream dict as one JSON text block.
        content = getattr(result, 'content', ()) or ()
        try:
            status = json.loads(content[0].text)
        except (IndexError, AttributeError, TypeError, ValueError):
            status = {}
    if is_error(result) or not isinstance(status, dict) or status.get('state') not in {'ready', 'ai'}:
        raise DesktopStopped(STOPPED)
    generation = status.get('generation')
    if type(generation) is not int:
        raise DesktopStopped(STOPPED)
    if turn is not None:
        previous = turn.generation.get(name, generation)
        # A call may claim ready -> AI once. Additional changes mean the lease was lost.
        if not previous <= generation <= previous + int(after and status['state'] == 'ai'):
            raise DesktopStopped(STOPPED)
        turn.generation[name] = generation


def capture_result(name: str, result, provider: str | None) -> dict:
    """Keep raw text and images out of ToolObservation, hooks, and event logs."""
    from odessy.authority.redaction import redact_value

    turn = _turn.get()
    if is_error(result) or turn is None:
        return {'status': 'error', 'error': 'Windows-MCP did not complete the action.'}
    key = len(turn.frames) + 1
    value = structured(result)
    text = []
    photos = []
    for block in getattr(result, 'content', ()) or ():
        if getattr(block, 'type', None) == 'text' and isinstance(block.text, str):
            text.append(block.text[:80_000])
        elif getattr(block, 'type', None) == 'image' and len(photos) < 2:
            mime = getattr(block, 'mimeType', None) or getattr(block, 'mime_type', None)
            data = getattr(block, 'data', None)
            if mime in {'image/png', 'image/jpeg', 'image/webp'} and isinstance(data, str) and len(data) <= 12_000_000:
                try:
                    photos.append(ModelPhoto(f'desktop-{key}-{len(photos)}', b64decode(data, validate=True), mime))
                except ValueError:
                    continue
    payload = {}
    if value is not None:
        payload['result'] = value
    if text:
        payload['content'] = '\n'.join(text)[:80_000]
    # Keep only the latest images in memory; prior text still carries element labels.
    for previous, frame in turn.frames.items():
        if frame.photos and photos:
            turn.frames[previous] = _Frame(frame.name, frame.data, (), frame.provider)
    turn.frames[key] = _Frame(name, redact_value(payload), tuple(photos), provider)
    return {'status': 'ok', 'desktop_observation': key}


def local_endpoint(endpoint: str) -> bool:
    """Require a literal loopback address (no DNS-controlled destination)."""
    try:
        url = urlsplit(endpoint)
        return (url.scheme == 'http' and not url.username and not url.password
                and ip_address(url.hostname or '').is_loopback)
    except ValueError:
        return False


def model_observation(observation, *, local=False, provider=None):
    """Resolve a private result only at an authorized model transport."""
    turn = _turn.get()
    key = observation.result.get('desktop_observation')
    frame = turn.frames.get(key) if turn and type(key) is int else None
    if frame is None or frame.name != observation.request.name:
        return observation.result, ()
    if local or (provider and provider == frame.provider):
        return {'status': 'ok', **frame.data}, frame.photos
    return {'status': 'withheld', 'reason': 'Desktop data is not authorized for this model destination.'}, ()
