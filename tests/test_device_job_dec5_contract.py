"""Combined chat workflow uses the real preview adapter and durable job service."""
import asyncio

import httpx

from odessy.devices.preview import create_preview_app
from odessy.devices.job_simulator import fixture_png
from odessy.devices.simulated import SimulatedFleet


def test_chat_jobs_cancel_disconnect_image_and_restore(tmp_path, monkeypatch):
    monkeypatch.setenv('ODESSY_RUNTIME_ENGINE', 'legacy')
    monkeypatch.setenv('ODESSY_DEPLOYMENT', 'single')
    monkeypatch.setenv('ODESSY_SESSION_STATE_DIR', str(tmp_path / 'sessions'))

    async def run():
        now = [0.0]
        fleet = SimulatedFleet(tmp_path / 'jobs.sqlite', latency=0.03, clock=lambda: now[0])
        app = create_preview_app(tmp_path, 'fixture-token', fleet=fleet)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url='http://test', headers={'Authorization': 'Bearer fixture-token'}) as client:
                    sid = (await client.post('/v1/sessions')).json()['id']
                    route = '/v1/sessions/' + sid
                    async def until(predicate):
                        for _ in range(500):
                            value = predicate()
                            if value:
                                return value
                            await asyncio.sleep(.01)
                        raise AssertionError('Timed out waiting for the chat workflow')
                    async def settle():
                        await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                    async def approve(text):
                        response = await client.post(route + '/turns', json={'text': text})
                        assert response.status_code == 202, response.text
                        controller = app.state.sessions[sid]
                        plan = await until(lambda: next((p for p in controller.interactions.pending
                                                         if p['kind'] == 'approval'), None))
                        assert plan['target_identity']['session_id'] == sid
                        response = await client.post(route + '/approvals/' + plan['id'], json={'approved': True})
                        assert response.status_code == 200, response.text
                    await approve('atlas status')
                    await settle()
                    assert fleet.jobs[-1].state == 'completed'
                    assert fleet.jobs[-1].device_id == 'sim-atlas-001'

                    fleet.latency = 5
                    fleet.confirm_cancellation = False
                    await approve('atlas status')
                    job = await until(lambda: next((j for j in fleet.jobs if j.state == 'running'), None))
                    job_route = route + '/device-jobs/' + job.id
                    response = await client.post(job_route + '/cancel')
                    assert response.json()['cancel_requested'] and response.json()['state'] == 'running'
                    assert len(fleet.transport.cancel_requests) == 1
                    # A request alone must not claim the device stopped.
                    fleet.confirm_cancellation = True
                    await settle()
                    assert (await client.get(job_route)).json()['state'] == 'cancelled'

                    await approve('atlas status')
                    job = await until(lambda: next((j for j in fleet.jobs if j.state == 'running'), None))
                    response = await client.post('/v1/preview/devices/' + job.device_id + '/disconnect')
                    assert response.status_code == 200 and not response.json()['connected']
                    await settle()
                    assert fleet.service.get(sid, job.id).state == 'unconfirmed'

                    await approve('nova status')
                    job = await until(lambda: next((j for j in fleet.jobs if j.state == 'running'), None))
                    now[0] = 31.0
                    await settle()
                    assert fleet.service.get(sid, job.id).state == 'unconfirmed'

                    fleet.latency = .03
                    await approve('nova image')
                    await settle()
                    image_job = fleet.jobs[-1]
                    assert image_job.state == 'completed' and image_job.operation == 'device.image'
                    ref = image_job.artifact
                    image_route = route + '/device-jobs/' + image_job.id + '/artifacts/' + ref.artifact_id
                    image = await client.get(image_route)
                    assert image.status_code == 200 and image.content == fixture_png()
                    snapshot = (await client.get(route)).json()
                    cid = snapshot['conversation_id']
                    assert ref.artifact_id in str(snapshot['history'])
                    saved = await client.get('/v1/conversations/' + cid + '/messages')
                    assert ref.artifact_id in saved.text and 'unconfirmed' in saved.text
                    assert (await client.get(image_route, headers={'Authorization': 'Bearer wrong'})).status_code == 401
                    other = (await client.post('/v1/sessions')).json()['id']
                    assert (await client.get(image_route.replace(sid, other))).status_code == 404
                    assert (await client.delete(route)).status_code == 204
                    assert (await client.get(image_route)).status_code == 404
                    before = len(fleet.transport.dispatched)
                    conversation = (await client.get('/v1/conversations/' + cid)).json()
                    restored = await client.post('/v1/conversations/' + cid + '/resume',
                        json={'expected_revision': conversation['revision']})
                    assert restored.status_code == 200, restored.text
                    restored_sid = restored.json()['session_id']
                    assert restored_sid != sid
                    assert ref.artifact_id in str((await client.get('/v1/conversations/' + cid + '/messages')).json())
                    restored_image = image_route.replace(sid, restored_sid)
                    assert (await client.get(restored_image)).content == fixture_png()
                    old_job = route + '/device-jobs/' + image_job.id
                    assert (await client.post(old_job.replace(sid, restored_sid) + '/cancel')).status_code == 404
                    assert len(fleet.transport.dispatched) == before
        finally:
            fleet.close()

        # Rebuild both application and job service from disk, as after a process restart.
        restarted = SimulatedFleet(tmp_path / 'jobs.sqlite')
        app = create_preview_app(tmp_path, 'fixture-token', fleet=restarted)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url='http://test', headers={'Authorization': 'Bearer fixture-token'}) as client:
                    assert (await client.get(restored_image)).status_code == 404
                    original_restore = await client.post('/v1/sessions', json={'restore': sid})
                    assert original_restore.status_code == 409
                    assert sid not in app.state.sessions
                    conversation = (await client.get('/v1/conversations/' + cid)).json()
                    response = await client.post('/v1/conversations/' + cid + '/resume',
                        json={'expected_revision': conversation['revision']})
                    assert response.status_code == 200, response.text
                    new_sid = response.json()['session_id']
                    response = await client.get(image_route.replace(sid, new_sid))
                    assert response.status_code == 200 and response.content == image.content
                    assert (await client.get('/v1/preview/devices')).json()['jobs']
                    assert not restarted.transport.dispatched
                    unrelated = (await client.post('/v1/sessions')).json()['id']
                    assert (await client.get(image_route.replace(sid, unrelated))).status_code == 404
        finally:
            restarted.close()
    asyncio.run(run())
