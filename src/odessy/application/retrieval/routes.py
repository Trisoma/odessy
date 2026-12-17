"""HTTP routes for opt-in local document retrieval (B12)."""
import asyncio

from .service import MAX_LIMIT, MAX_QUERY, RetrievalService
from ..conversations.store import StorageError
from ..wire import fail, int_arg, invalid, json_body, only


def register(app, dependencies, *, service: RetrievalService) -> None:
    from fastapi import Request
    from fastapi.responses import Response

    @app.get('/v1/projects/{project_id}/documents')
    async def list_documents(project_id: str):
        try:
            documents = await asyncio.to_thread(service.documents, project_id)
            return {'version': 1, 'documents': documents}
        except StorageError as exc:
            raise fail(exc) from None

    @app.post('/v1/projects/{project_id}/documents', status_code=201)
    async def index_document(project_id: str, request: Request):
        data = await json_body(request)
        only(data, {'session_id', 'service_instance_id', 'path'})
        for field in ('session_id', 'service_instance_id', 'path'):
            if not isinstance(data.get(field), str) or not data[field]:
                raise invalid(f'{field} is required')
        try:
            return await service.ingest(
                project_id, session_id=data['session_id'],
                service_instance_id=data['service_instance_id'], path=data['path'])
        except Exception as exc:  # inspector errors carry 4xx status
            if getattr(exc, 'status', None) is None:
                raise
            raise fail(exc) from None

    @app.delete('/v1/projects/{project_id}/documents/{document_id}', status_code=204)
    async def remove_document(project_id: str, document_id: str, request: Request):
        data = await json_body(request)
        only(data, {'expected_revision'})
        if 'expected_revision' not in data:
            raise invalid('expected_revision is required')
        try:
            await asyncio.to_thread(service.delete, project_id, document_id,
                                    expected_revision=data['expected_revision'])
        except StorageError as exc:
            raise fail(exc) from None
        return Response(status_code=204)

    @app.get('/v1/projects/{project_id}/retrieve')
    async def retrieve(project_id: str, session_id: str, query: str,
                       service_instance_id: str | None = None, limit: str | None = None):
        if not 1 <= len(query) <= MAX_QUERY:
            raise invalid(f'query must be 1-{MAX_QUERY} characters')
        limit_value = int_arg(limit, 'limit', 5, minimum=1, maximum=MAX_LIMIT)
        try:
            result = await service.search(project_id, query, session_id=session_id,
                                          service_instance_id=service_instance_id,
                                          limit=limit_value)
            return {'version': 1, **result}
        except Exception as exc:
            if getattr(exc, 'status', None) is None:
                raise
            raise fail(exc) from None


def create_registrar(service: RetrievalService):
    def registrar(app, dependencies):
        register(app, dependencies, service=service)
    return registrar
