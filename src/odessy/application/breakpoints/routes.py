"""HTTP routes for the breakpoint timeline and task-level undo.

Registration contract: ``register(app, dependencies, *, service)``. Like the
conversation routes, listing and undo here never construct an engine; undo may
request an approved file rollback through the injected checkpoint owner.

These routes are backend only — the desktop UI is intentionally out of scope
for this change.
"""
import asyncio

from .service import BreakpointService
from ..checkpoints.service import CheckpointError
from ..conversations.store import StorageError
from ..wire import fail, int_arg, invalid, json_body, only


def register(app, dependencies, *, service: BreakpointService) -> None:
    from fastapi import HTTPException, Request

    if not isinstance(service, BreakpointService):
        raise TypeError('service must be a BreakpointService')

    @app.get('/v1/conversations/{cid}/breakpoints')
    async def list_breakpoints(cid: str, limit: str | None = None):
        try:
            return await asyncio.to_thread(
                service.list, cid, limit=int_arg(limit, 'limit', 200, minimum=1, maximum=500))
        except StorageError as exc:
            raise fail(exc) from None

    @app.post('/v1/conversations/{cid}/undo')
    async def undo_conversation(cid: str, request: Request):
        data = await json_body(request)
        only(data, {'breakpoint_id', 'expected_revision', 'session_id'})
        if not isinstance(data.get('breakpoint_id'), str):
            raise invalid('breakpoint_id is required')
        rev = data.get('expected_revision')
        if isinstance(rev, bool) or not isinstance(rev, int):
            raise invalid('expected_revision must be an integer')
        sid = data.get('session_id')
        if sid is not None and (not isinstance(sid, str) or not sid.strip()):
            raise invalid('session_id must be a string')
        try:
            if sid:
                # A live session id enables the approved file rollback path.
                return await service.undo_async(
                    cid, data['breakpoint_id'], expected_revision=rev, session_id=sid)
            return await asyncio.to_thread(
                service.undo, cid, data['breakpoint_id'],
                expected_revision=rev, session_id=sid)
        except CheckpointError as exc:
            raise HTTPException(exc.status, detail={'code': 'checkpoint_error',
                                                    'message': exc.message, **exc.details}) from None
        except StorageError as exc:
            raise fail(exc) from None


def create_registrar(service: BreakpointService):
    """Return a registrar usable as an AgentBasics registrar."""
    def registrar(app, dependencies):
        register(app, dependencies, service=service)
    return registrar
