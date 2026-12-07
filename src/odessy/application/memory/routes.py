"""HTTP routes for explicit project memory (B11)."""
import asyncio

from .service import MemoryService
from ..context.wire import detail, only
from ..conversations.store import Invalid, StorageError


def register(app, dependencies, *, service: MemoryService) -> None:
    from fastapi import HTTPException, Request
    from fastapi.responses import Response

    def fail(exc: StorageError):
        return HTTPException(status_code=exc.status, detail=detail(exc))

    async def json_body(request: Request):
        try:
            data = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, {'code': 'invalid', 'message': 'Expected a JSON object'})
        if not isinstance(data, dict):
            raise HTTPException(400, {'code': 'invalid', 'message': 'Expected a JSON object'})
        return data

    async def call(function, *args, **kwargs):
        try:
            return await asyncio.to_thread(function, *args, **kwargs)
        except StorageError as exc:
            raise fail(exc) from None

    @app.get('/v1/projects/{project_id}/memory')
    async def list_memory(project_id: str):
        items = await call(service.list, project_id)
        return {'version': 1, 'items': items}

    @app.post('/v1/projects/{project_id}/memory', status_code=201)
    async def create_memory(project_id: str, request: Request):
        data = await json_body(request)
        try:
            only(data, {'text'})
        except Invalid as exc:
            raise fail(exc) from None
        if 'text' not in data:
            raise HTTPException(400, {'code': 'invalid', 'message': 'text is required'})
        return await call(service.create, project_id, data['text'])

    @app.get('/v1/projects/{project_id}/memory/candidates')
    async def list_candidates(project_id: str, status: str | None = None):
        items = await call(service.candidates, project_id, status=status)
        return {'version': 1, 'items': items}

    @app.post('/v1/projects/{project_id}/memory/candidates', status_code=201)
    async def propose_candidate(project_id: str, request: Request):
        data = await json_body(request)
        try:
            only(data, {'text', 'kind', 'confidence', 'conversation_id'})
        except Invalid as exc:
            raise fail(exc) from None
        if 'text' not in data:
            raise HTTPException(400, {'code': 'invalid', 'message': 'text is required'})
        return await call(service.propose, project_id, data['text'],
                          kind=data.get('kind', 'fact'),
                          confidence=data.get('confidence', 0.7),
                          conversation_id=data.get('conversation_id'))

    @app.post('/v1/projects/{project_id}/memory/candidates/{candidate_id}/approve')
    async def approve_candidate(project_id: str, candidate_id: str, request: Request):
        raw = await request.body()
        mode = 'create'
        if raw.strip():
            data = await json_body(request)
            try:
                only(data, {'mode'})
            except Invalid as exc:
                raise fail(exc) from None
            mode = data.get('mode', 'create')
        return await call(service.approve, project_id, candidate_id, mode=mode)

    @app.post('/v1/projects/{project_id}/memory/candidates/{candidate_id}/reject')
    async def reject_candidate(project_id: str, candidate_id: str):
        return await call(service.reject, project_id, candidate_id)

    @app.post('/v1/projects/{project_id}/memory/candidates/batch')
    async def batch_candidates(project_id: str, request: Request):
        data = await json_body(request)
        try:
            only(data, {'candidate_ids', 'action', 'mode'})
        except Invalid as exc:
            raise fail(exc) from None
        if 'candidate_ids' not in data or 'action' not in data:
            raise HTTPException(400, {'code': 'invalid',
                                      'message': 'candidate_ids and action are required'})
        return await call(
            service.batch_candidates,
            project_id,
            candidate_ids=data['candidate_ids'],
            action=data['action'],
            mode=data.get('mode', 'create'),
        )

    @app.post('/v1/projects/{project_id}/memory/candidates/prune')
    async def prune_candidates(project_id: str, request: Request):
        raw = await request.body()
        data = {}
        if raw.strip():
            data = await json_body(request)
            try:
                only(data, {'max_age_days', 'max_pending'})
            except Invalid as exc:
                raise fail(exc) from None
        removed = await call(
            service.prune_stale_candidates,
            project_id,
            max_age_days=data.get('max_age_days', 30),
            max_pending=data.get('max_pending', 200),
        )
        return {'version': 1, 'removed': removed}

    @app.patch('/v1/projects/{project_id}/memory/{memory_id}')
    async def patch_memory(project_id: str, memory_id: str, request: Request):
        data = await json_body(request)
        try:
            only(data, {'expected_revision', 'text', 'enabled'})
        except Invalid as exc:
            raise fail(exc) from None
        if 'expected_revision' not in data:
            raise HTTPException(400, {'code': 'invalid',
                                      'message': 'expected_revision is required'})
        return await call(service.patch, project_id, memory_id,
                          expected_revision=data['expected_revision'],
                          text=data.get('text'), enabled=data.get('enabled'))

    @app.delete('/v1/projects/{project_id}/memory/{memory_id}', status_code=204)
    async def delete_memory(project_id: str, memory_id: str, request: Request):
        data = await json_body(request)
        try:
            only(data, {'expected_revision'})
        except Invalid as exc:
            raise fail(exc) from None
        if 'expected_revision' not in data:
            raise HTTPException(400, {'code': 'invalid',
                                      'message': 'expected_revision is required'})
        await call(service.delete, project_id, memory_id,
                   expected_revision=data['expected_revision'])
        return Response(status_code=204)


def create_registrar(service: MemoryService):
    def registrar(app, dependencies):
        register(app, dependencies, service=service)
    return registrar
