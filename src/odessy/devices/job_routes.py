"""Session-scoped job reads/cancellation. No target selection or submission API."""
from dataclasses import asdict


def register(app, service):
    # Registration must occur on create_app's bearer-authenticated application.
    # The enclosing application owns session restoration and authentication.
    from fastapi import HTTPException
    from fastapi.responses import Response

    def read(sid, job_id):
        if sid not in app.state.sessions:
            raise HTTPException(404, 'Session not found')
        try:
            return service.get(sid, job_id)
        except KeyError:
            raise HTTPException(404, 'Device job not found in this session')

    @app.get('/v1/sessions/{sid}/device-jobs')
    async def list_device_jobs(sid: str):
        if sid not in app.state.sessions:
            raise HTTPException(404, 'Session not found')
        return {'jobs': [asdict(service.get(sid, job.id)) for job in service.list_jobs() if job.session_id == sid]}

    @app.get('/v1/sessions/{sid}/device-jobs/{job_id}')
    async def get_device_job(sid: str, job_id: str):
        return asdict(read(sid, job_id))

    @app.post('/v1/sessions/{sid}/device-jobs/{job_id}/cancel')
    async def cancel_device_job(sid: str, job_id: str):
        read(sid, job_id)
        return asdict(service.cancel(sid, job_id))

    def read_conversation(cid):
        conversations = getattr(app.state, 'conversations', None)
        if conversations is None:
            raise HTTPException(404, 'Conversation not found')
        from odessy.application.conversations.store import NotFound
        try:
            conversations.store.get(cid)
        except (NotFound, KeyError):
            raise HTTPException(404, 'Conversation not found')

    @app.get('/v1/conversations/{cid}/device-jobs')
    async def conversation_jobs(cid: str):
        read_conversation(cid)
        return {'jobs': [asdict(job) for job in service.list_jobs() if job.conversation_id == cid]}

    @app.get('/v1/conversations/{cid}/device-jobs/{job_id}/artifacts/{artifact_id}')
    async def conversation_artifact(cid: str, job_id: str, artifact_id: str):
        read_conversation(cid)
        job = next((job for job in service.list_jobs()
                    if job.id == job_id and job.conversation_id == cid), None)
        if job is None:
            raise HTTPException(404, 'Device job not found in this conversation')
        return image(job, artifact_id)

    @app.get('/v1/sessions/{sid}/device-jobs/{job_id}/artifacts/{artifact_id}')
    async def get_device_artifact(sid: str, job_id: str, artifact_id: str):
        return image(read(sid, job_id), artifact_id)

    def image(job, artifact_id):
        if job.artifact is None or job.artifact.artifact_id != artifact_id:
            raise HTTPException(404, 'Artifact not found in this job')
        try:
            data = service.read_artifact(job.session_id, job.id, job.artifact)
        except KeyError:
            raise HTTPException(404, 'Artifact not found in this session')
        except ValueError:
            raise HTTPException(409, 'Artifact integrity check failed')
        return Response(data, media_type=job.artifact.media_type, headers={
            'Content-Length': str(job.artifact.byte_size), 'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff'})
