import asyncio
import httpx

from odessy.devices.preview import create_preview_app
from odessy.devices.simulated import SimulatedFleet


def test_chat_inventory_and_saved_results_preserve_owner(tmp_path, monkeypatch):
    monkeypatch.setenv('ODESSY_RUNTIME_ENGINE', 'legacy')
    monkeypatch.setenv('ODESSY_DEPLOYMENT', 'single')

    async def flow():
        fleet = SimulatedFleet(tmp_path / 'jobs.sqlite', latency=.01, include_laptop=True)
        app = create_preview_app(tmp_path, 'fixture-token', fleet=fleet)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                    headers={'Authorization': 'Bearer fixture-token'}) as client:
                    created = (await client.post('/v1/sessions')).json()
                    sid, cid = created['id'], created['conversation_id']
                    route = f'/v1/sessions/{sid}'
                    inventory = created['chat_devices']
                    assert len(inventory) == 3
                    assert inventory[0]['name'] == 'atlas (Pi)'
                    assert inventory[-1]['kind'] == 'local'
                    assert not fleet.jobs

                    async def pending(kind):
                        async def wait():
                            while True:
                                entries = app.state.sessions[sid].interactions.pending
                                found = next((p for p in entries if p['kind'] == kind), None)
                                if found:
                                    return found
                                task = app.state.turn_tasks.get(sid)
                                if task is None or task.done():
                                    raise AssertionError('Turn ended before requesting ' + kind)
                                await asyncio.sleep(.01)
                        return await asyncio.wait_for(wait(), 20)

                    async def submit(text, device_id, operation='device.status'):
                        response = await client.post(route + '/turns', json={'text': text})
                        assert response.status_code == 202, response.text
                        plan = await pending('approval')
                        assert plan['target_identity']['device_id'] == device_id
                        assert plan['target_identity']['session_id'] == sid
                        assert plan['operation'] == operation
                        assert plan['arguments'] == {'device_id': device_id}
                        assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': True})).status_code == 200
                        await asyncio.gather(*tuple(app.state.turn_tasks.values()))

                    await submit('Check the Pi', 'sim-atlas-001')
                    await submit('nova image', 'sim-nova-002', 'device.image')
                    await submit('check this laptop', 'local-laptop')
                    assert fleet.jobs[-1].result['simulated'] is False
                    assert fleet.jobs[-1].result['system']
                    owner_image = fleet.jobs[-2]
                    history_route = f'/v1/conversations/{cid}/device-jobs'
                    image_route = f'{history_route}/{owner_image.id}/artifacts/{owner_image.artifact.artifact_id}'
                    recorded = (await client.get(history_route)).json()['jobs']
                    assert {j['session_id'] for j in recorded} == {sid}
                    assert (await client.get(history_route, headers={'Authorization':'Bearer wrong'})).status_code == 401
                    assert (await client.get(image_route, headers={'Authorization':'Bearer wrong'})).status_code == 401
                    image = await client.get(image_route)
                    assert image.status_code == 200
                    before = len(fleet.transport.dispatched)
                    assert (await client.delete(route)).status_code == 204
                    assert (await client.get(route + '/device-jobs')).status_code == 404
                    assert (await client.get(image_route)).content == image.content
                    conversation = (await client.get('/v1/conversations/' + cid)).json()
                    resumed = await client.post('/v1/conversations/' + cid + '/resume', json={'expected_revision': conversation['revision']})
                    assert resumed.status_code == 200, resumed.text
                    new_sid = resumed.json()['session_id']
                    assert new_sid != sid
                    assert (await client.get(f'/v1/sessions/{new_sid}/device-jobs/{owner_image.id}')).status_code == 404
                    assert (await client.get(history_route)).json()['jobs'][1]['session_id'] == sid
                    assert (await client.get(image_route)).content == image.content
                    assert len(fleet.transport.dispatched) == before
                    response = await client.post(f'/v1/sessions/{new_sid}/turns', json={'text':'thanks'})
                    assert response.status_code == 202
                    await asyncio.wait_for(asyncio.gather(*tuple(app.state.turn_tasks.values())), 20)
                    snapshot = (await client.get(f'/v1/sessions/{new_sid}')).json()
                    assert not snapshot['running']
                    assert snapshot['history'][-1]['user'] == 'thanks'
                    assert 'saved device results' in snapshot['history'][-1]['assistant']
                    assert len(fleet.transport.dispatched) == before
                    other = (await client.post('/v1/sessions')).json()['conversation_id']
                    assert (await client.get(image_route.replace(cid, other))).status_code == 404
                    assert (await client.get(history_route.replace(cid, other))).json()['jobs'] == []
                    await client.post('/v1/preview/devices/sim-atlas-001/disconnect')
                    updated = (await client.get(f'/v1/sessions/{new_sid}')).json()
                    assert not updated['chat_devices'][0]['connected']
                    assert updated['events'][-1]['type'] == 'devices_changed'
        finally:
            fleet.close()
    asyncio.run(flow())


def test_inventory_only_projects_connections_attached_to_chat(monkeypatch):
    from types import SimpleNamespace
    from odessy.application.session import SessionController

    def device(identity, name, revoked=False):
        return SimpleNamespace(connection_id=identity, revoked=revoked,
                               public=lambda: {'name': name, 'target': identity})

    atlas, nova = device('atlas-id', 'Pi'), device('nova-id', 'Nova', True)
    monkeypatch.setattr('odessy.tools.ssh_executor.connections', lambda: (atlas, nova))
    laptop = SessionController.chat_devices(SimpleNamespace())
    assert [d['id'] for d in laptop] == ['local-laptop']
    legacy = SessionController.chat_devices(SimpleNamespace(_ssh_command_connection=atlas))
    assert [d['name'] for d in legacy] == ['This laptop', 'Pi']
    fleet = SessionController.chat_devices(SimpleNamespace(_ssh_command_fleet=True))
    assert [d['id'] for d in fleet] == ['local-laptop', 'atlas-id', 'nova-id']
    assert [d['connected'] for d in fleet] == [True, True, False]
    assert not any(d['simulated'] for d in fleet)
    assert not atlas.revoked and nova.revoked
