import asyncio

import httpx

from odessy.application.api import create_app
from odessy.application.bootstrap import create_controller
from odessy.devices.simulated import DeviceFixtureModel, SimulatedFleet


def test_device_workflow_through_service_approval_and_saved_history(tmp_path, monkeypatch):
    monkeypatch.setenv('ODESSY_CONFIG_FILE', str(tmp_path / 'config.toml'))
    monkeypatch.setenv('ODESSY_SESSION_STATE_DIR', str(tmp_path / 'sessions'))
    monkeypatch.setenv('ODESSY_RUNTIME_ENGINE', 'legacy')
    monkeypatch.setenv('ODESSY_DEPLOYMENT', 'single')
    async def run():
        fleet = SimulatedFleet()
        async def factory(restore=None, runtime=None):
            controller = await create_controller(workspace=tmp_path, model=DeviceFixtureModel(fleet),
                use_fake_model=True, simulated_fleet=fleet, restore=restore, runtime_selection='legacy')
            return controller
        app = create_app(factory, token='test-device-token', conversations_enabled=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                                   headers={'Authorization': 'Bearer test-device-token'}) as client:
            sid = (await client.post('/v1/sessions')).json()['id']
            route = '/v1/sessions/' + sid
            controller = app.state.sessions[sid]
            async def pending(kind):
                for _ in range(300):
                    snap = (await client.get(route)).json()
                    entries = snap.get('pending_approvals', []) if kind == 'approval' else snap.get('pending_questions', [])
                    if not entries:
                        entries = [e for e in controller.interactions.pending if e['kind'] == kind]
                    if entries: return entries[0]
                    if not app.state.turn_tasks: break
                    await asyncio.sleep(.01)
                raise AssertionError(controller.public_snapshot())
            async def settle():
                await asyncio.gather(*app.state.turn_tasks.values())
            for alias, device_id in [('atlas', 'sim-atlas-001'), ('nova', 'sim-nova-002')]:
                response = await client.post(route + '/turns', json={'text': alias + ' status'})
                assert response.status_code == 202, response.text
                plan = await pending('approval')
                assert plan['operation'] == 'device.status'
                assert plan['target_identity']['device_id'] == device_id
                assert plan['target_identity']['session_id'] == sid
                assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': True})).status_code == 200
                await settle()
                assert device_id in str((await client.get(route)).json()['history'])
            await client.post(route + '/turns', json={'text': 'device status'})
            question = await pending('question')
            assert (await client.post(route + '/questions/' + question['id'], json={'answer': 'nova'})).status_code == 200
            plan = await pending('approval')
            assert plan['target_identity']['device_id'] == 'sim-nova-002'
            assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': False})).status_code == 200
            await settle()
            assert [j.device_id for j in fleet.jobs] == ['sim-atlas-001', 'sim-nova-002']
            cid = (await client.get(route)).json()['conversation_id']
            saved = await client.get('/v1/conversations/' + cid + '/messages')
            assert saved.status_code == 200, saved.text
            assert 'sim-atlas-001' in saved.text and 'sim-nova-002' in saved.text
            await client.post(route + '/turns', json={'text': 'atlas status'})
            plan = await pending('approval')
            fleet.set_connected('sim-atlas-001', False)
            await client.post(route + '/approvals/' + plan['id'], json={'approved': True})
            await settle()
            assert len(fleet.jobs) == 2
            assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': True})).status_code in (404,409)
            await client.delete(route)
            reopened = await client.get('/v1/conversations/' + cid + '/messages')
            assert reopened.status_code == 200
            assert 'sim-atlas-001' in reopened.text and 'sim-nova-002' in reopened.text
        for c in tuple(app.state.sessions.values()): await c.close()
        app.state.ssh_connections.close()
        app.state.conversations.store.close()
    asyncio.run(run())
