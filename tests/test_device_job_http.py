"""Authenticated device job routes exercise the production application middleware."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from odessy.application.api import create_app
from odessy.application.artifacts import ArtifactStore
from odessy.application.session import SessionController
from odessy.devices.jobs import DeviceJobService
from odessy.devices.job_simulator import SimulatedDeviceTransport, fixture_png


def test_service_cancel_and_image_routes_are_session_scoped(tmp_path):
    async def run():
        store, transport = ArtifactStore(tmp_path/'jobs.sqlite'), SimulatedDeviceTransport()
        service = DeviceJobService(store, transport)
        transport.service = service
        def factory():
            return SessionController(model_factory=lambda name:name, agent_factory=lambda *a,**k:None,
                                     profiles={'local':{}})
        app = create_app(factory, token='device-test-token', device_jobs=service)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                headers={'Authorization':'Bearer device-test-token'}
                sid=(await client.post('/v1/sessions',headers=headers)).json()['id']
                other=(await client.post('/v1/sessions',headers=headers)).json()['id']
                identity=SimpleNamespace(id='existing-dec5-job-id',session_id=sid,device_id='sim-nova-002',
                                         alias='nova',generation=1,operation='device.image')
                job=service.admit(identity)
                route=f'/v1/sessions/{sid}/device-jobs/{job.id}'
                for method,path in [('GET',route),('POST',route+'/cancel'),('GET',route+'/artifacts/unknown')]:
                    assert (await client.request(method,path)).status_code==401
                assert (await client.get(route,headers=headers)).json()['id']==identity.id
                assert (await client.post(f'/v1/sessions/{sid}/device-jobs',headers=headers,json={})).status_code==404
                assert (await client.post(f'/v1/sessions/{other}/device-jobs/{job.id}/cancel',headers=headers)).status_code==404
                service.dispatch(sid,job.id)
                completed=transport.complete(job,image=True)
                response=await client.get(route,headers=headers)
                reference=response.json()['artifact']
                assert reference['job_id']==identity.id
                url=route+'/artifacts/'+reference['artifact_id']
                image=await client.get(url,headers=headers)
                assert image.status_code==200 and image.content==fixture_png()
                assert image.headers['content-type']=='image/png'
                assert image.headers['content-length']==str(len(fixture_png()))
                assert image.headers['cache-control']=='no-store'
                assert 'content-disposition' not in image.headers
                wrong=url.replace(sid,other)
                assert (await client.get(wrong,headers=headers)).status_code==404
                assert (await client.get(route+'/artifacts/wrong',headers=headers)).status_code==404
                assert (await client.post(route+'/cancel',headers=headers)).json()['state']=='completed'
                queued=service.admit(SimpleNamespace(**{**vars(identity),'id':'queued-job'}))
                cancel_route=f'/v1/sessions/{sid}/device-jobs/{queued.id}/cancel'
                assert (await client.post(cancel_route,headers=headers)).json()['state']=='cancelled'
                assert (await client.post(cancel_route,headers=headers)).json()['state']=='cancelled'
                assert len(transport.dispatched)==1 and not transport.cancel_requests
                assert (await client.delete(f'/v1/sessions/{sid}',headers=headers)).status_code==204
                assert (await client.get(url,headers=headers)).status_code==404
        store.close()
    asyncio.run(run())


def test_deadlines_watcher_runs_only_when_opted_in_and_is_disposed(tmp_path):
    async def run():
        store, transport = ArtifactStore(tmp_path/'jobs.sqlite'), SimulatedDeviceTransport()
        now=[0.0]
        service=DeviceJobService(store,transport,lambda:now[0])
        job=service.admit(SimpleNamespace(id='deadline-job',session_id='s',device_id='sim-atlas-001',
                     alias='atlas',generation=1,operation='device.status'),timeout=2)
        app=create_app(lambda:None,token='test',device_jobs=service)
        async with app.router.lifespan_context(app):
            now[0]=3.0
            for _ in range(50):
                await asyncio.sleep(.01)
                with store.lock:
                    state=service._get('s',job.id).state
                if state=='failed':break
            assert state=='failed'
        assert not [t for t in asyncio.all_tasks() if 'watch_deadlines' in repr(t.get_coro())]
        assert not transport.dispatched
        store.close()
    asyncio.run(run())


def test_routes_do_not_exist_without_explicit_service():
    async def run():
        app=create_app(lambda:None,token='test')
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                                         headers={'Authorization':'Bearer test'}) as client:
                assert (await client.get('/v1/sessions/s/device-jobs/j')).status_code==404
    asyncio.run(run())
