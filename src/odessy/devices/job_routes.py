"""Session-scoped job reads/cancellation. No target selection or submission API."""
from dataclasses import asdict


def register(app, service):
    # Registration must occur on create_app's bearer-authenticated application.
    # The enclosing application owns session restoration and authentication.
    from fastapi import HTTPException
    from fastapi.responses import Response

    def read(sid, job_id, *, historical=True):
        if sid not in app.state.sessions:
            raise HTTPException(404, 'Session not found')
        try:
            return service.get(sid, job_id)
        except KeyError:
            if historical:
                cid = getattr(app.state.sessions[sid], '_conversation_id', None)
                try:
                    return service.historical_job(job_id, cid)
                except KeyError:
                    pass
            raise HTTPException(404, 'Device job not found in this session')

    @app.get('/v1/sessions/{sid}/device-jobs/{job_id}')
    async def get_device_job(sid: str, job_id: str):
        return asdict(read(sid, job_id))

    @app.post('/v1/sessions/{sid}/device-jobs/{job_id}/cancel')
    async def cancel_device_job(sid: str, job_id: str):
        read(sid, job_id, historical=False)
        return asdict(service.cancel(sid, job_id))

    @app.get('/v1/sessions/{sid}/device-jobs/{job_id}/artifacts/{artifact_id}')
    async def get_device_artifact(sid: str, job_id: str, artifact_id: str):
        job = read(sid, job_id)
        if job.artifact is None or job.artifact.artifact_id != artifact_id:
            raise HTTPException(404, 'Artifact not found in this job')
        try:
            data = service.read_artifact(job.session_id, job_id, job.artifact)
        except KeyError:
            raise HTTPException(404, 'Artifact not found in this session')
        except ValueError:
            raise HTTPException(409, 'Artifact integrity check failed')
        return Response(data, media_type=job.artifact.media_type, headers={
            'Content-Length': str(job.artifact.byte_size), 'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff'})
