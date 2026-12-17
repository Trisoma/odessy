"""HTTP routes for explicit project and global user memory (B11)."""
import asyncio

from .service import MemoryService
from ..conversations.store import StorageError
from ..wire import fail, invalid, json_body, only


def register(app, dependencies, *, service: MemoryService) -> None:
    from fastapi import Request
    from fastapi.responses import Response

    async def call(function, *args, **kwargs):
        try:
            return await asyncio.to_thread(function, *args, **kwargs)
        except StorageError as exc:
            raise fail(exc) from None

    # -- project-scoped memory -------------------------------------------

    @app.get('/v1/projects/{project_id}/memory')
    async def list_memory(project_id: str):
        items = await call(service.list, project_id)
        return {'version': 1, 'items': items}

    @app.post('/v1/projects/{project_id}/memory', status_code=201)
    async def create_memory(project_id: str, request: Request):
        data = await json_body(request)
        only(data, {'text', 'kind', 'expires_at'})
        if 'text' not in data:
            raise invalid('text is required')
        return await call(service.create, project_id, data['text'],
                          kind=data.get('kind', 'fact'),
                          expires_at=data.get('expires_at'))

    @app.get('/v1/projects/{project_id}/memory/candidates')
    async def list_candidates(project_id: str, status: str | None = None):
        items = await call(service.candidates, project_id, status=status)
        return {'version': 1, 'items': items}

    @app.post('/v1/projects/{project_id}/memory/candidates', status_code=201)
    async def propose_candidate(project_id: str, request: Request):
        data = await json_body(request)
        only(data, {'text', 'kind', 'confidence', 'conversation_id', 'expires_at'})
        if 'text' not in data:
            raise invalid('text is required')
        return await call(service.propose, project_id, data['text'],
                          kind=data.get('kind', 'fact'),
                          confidence=data.get('confidence', 0.7),
                          conversation_id=data.get('conversation_id'),
                          expires_at=data.get('expires_at'))

    @app.post('/v1/projects/{project_id}/memory/candidates/{candidate_id}/approve')
    async def approve_candidate(project_id: str, candidate_id: str, request: Request):
        raw = await request.body()
        mode = 'create'
        if raw.strip():
            data = await json_body(request)
            only(data, {'mode'})
            mode = data.get('mode', 'create')
        return await call(service.approve, project_id, candidate_id, mode=mode)

    @app.post('/v1/projects/{project_id}/memory/candidates/{candidate_id}/reject')
    async def reject_candidate(project_id: str, candidate_id: str):
        return await call(service.reject, project_id, candidate_id)

    @app.post('/v1/projects/{project_id}/memory/candidates/batch')
    async def batch_candidates(project_id: str, request: Request):
        data = await json_body(request)
        only(data, {'candidate_ids', 'action', 'mode'})
        if 'candidate_ids' not in data or 'action' not in data:
            raise invalid('candidate_ids and action are required')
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
            only(data, {'max_age_days', 'max_pending'})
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
        only(data, {'expected_revision', 'text', 'enabled', 'expires_at'})
        if 'expected_revision' not in data:
            raise invalid('expected_revision is required')
        kwargs = {
            'expected_revision': data['expected_revision'],
            'text': data.get('text'),
            'enabled': data.get('enabled'),
        }
        if 'expires_at' in data:
            kwargs['expires_at'] = data['expires_at']
        return await call(service.patch, project_id, memory_id, **kwargs)

    @app.delete('/v1/projects/{project_id}/memory/{memory_id}', status_code=204)
    async def delete_memory(project_id: str, memory_id: str, request: Request):
        data = await json_body(request)
        only(data, {'expected_revision'})
        if 'expected_revision' not in data:
            raise invalid('expected_revision is required')
        await call(service.delete, project_id, memory_id,
                   expected_revision=data['expected_revision'])
        return Response(status_code=204)

    # -- global user-scoped memory ---------------------------------------

    @app.get('/v1/memory/global')
    async def list_global_memory():
        items = await call(service.list, None, scope='global')
        return {'version': 1, 'items': items}

    @app.post('/v1/memory/global', status_code=201)
    async def create_global_memory(request: Request):
        data = await json_body(request)
        only(data, {'text', 'kind', 'expires_at'})
        if 'text' not in data:
            raise invalid('text is required')
        return await call(service.create, None, data['text'],
                          kind=data.get('kind', 'preference'),
                          scope='global',
                          expires_at=data.get('expires_at'))

    @app.get('/v1/memory/global/candidates')
    async def list_global_candidates(status: str | None = None):
        items = await call(service.candidates, None, status=status, scope='global')
        return {'version': 1, 'items': items}

    @app.post('/v1/memory/global/candidates', status_code=201)
    async def propose_global_candidate(request: Request):
        data = await json_body(request)
        only(data, {'text', 'kind', 'confidence', 'conversation_id', 'expires_at'})
        if 'text' not in data:
            raise invalid('text is required')
        return await call(service.propose, None, data['text'],
                          kind=data.get('kind', 'preference'),
                          confidence=data.get('confidence', 0.7),
                          conversation_id=data.get('conversation_id'),
                          scope='global',
                          expires_at=data.get('expires_at'))

    @app.post('/v1/memory/global/candidates/{candidate_id}/approve')
    async def approve_global_candidate(candidate_id: str, request: Request):
        raw = await request.body()
        mode = 'create'
        if raw.strip():
            data = await json_body(request)
            only(data, {'mode'})
            mode = data.get('mode', 'create')
        return await call(service.approve, None, candidate_id, mode=mode, scope='global')

    @app.post('/v1/memory/global/candidates/{candidate_id}/reject')
    async def reject_global_candidate(candidate_id: str):
        return await call(service.reject, None, candidate_id, scope='global')

    @app.patch('/v1/memory/global/{memory_id}')
    async def patch_global_memory(memory_id: str, request: Request):
        data = await json_body(request)
        only(data, {'expected_revision', 'text', 'enabled', 'expires_at'})
        if 'expected_revision' not in data:
            raise invalid('expected_revision is required')
        kwargs = {
            'expected_revision': data['expected_revision'],
            'text': data.get('text'),
            'enabled': data.get('enabled'),
            'scope': 'global',
        }
        if 'expires_at' in data:
            kwargs['expires_at'] = data['expires_at']
        return await call(service.patch, None, memory_id, **kwargs)

    @app.delete('/v1/memory/global/{memory_id}', status_code=204)
    async def delete_global_memory(memory_id: str, request: Request):
        data = await json_body(request)
        only(data, {'expected_revision'})
        if 'expected_revision' not in data:
            raise invalid('expected_revision is required')
        await call(service.delete, None, memory_id,
                   expected_revision=data['expected_revision'], scope='global')
        return Response(status_code=204)


def create_registrar(service: MemoryService):
    def registrar(app, dependencies):
        register(app, dependencies, service=service)
    return registrar
