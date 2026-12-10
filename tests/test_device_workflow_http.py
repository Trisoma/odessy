import asyncio
from contextlib import aclosing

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
        app = create_app(factory, token='test-device-token', conversations_enabled=True, device_jobs=fleet.service)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                                   headers={'Authorization': 'Bearer test-device-token'}) as client:
            sid = (await client.post('/v1/sessions')).json()['id']
            route = '/v1/sessions/' + sid
            controller = app.state.sessions[sid]
            event_cursor = 0

            async def pending(kind):
                nonlocal event_cursor
                turn = app.state.turn_tasks[sid]

                async def request_event():
                    async with aclosing(controller.subscribe(after_id=event_cursor)) as events:
                        async for event in events:
                            if event['type'] == kind + '_required':
                                return event['id'], event['data']['id']
                    raise AssertionError('Session closed before requesting ' + kind)

                listener = asyncio.create_task(request_event())
                try:
                    done, _ = await asyncio.wait({turn, listener}, timeout=30,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    assert listener in done, f'Turn did not request {kind}; finished={turn.done()}'
                    event_cursor, interaction_id = listener.result()
                finally:
                    if not listener.done():
                        listener.cancel()
                        await asyncio.gather(listener, return_exceptions=True)
                response = await client.get(route)
                assert response.status_code == 200, response.text
                entries = response.json()[f'pending_{kind}s']
                assert len(entries) == 1 and entries[0]['id'] == interaction_id, entries
                return entries[0]

            async def settle():
                await asyncio.gather(*app.state.turn_tasks.values())

            async def submit(text):
                response = await client.post(route + '/turns', json={'text': text})
                assert response.status_code == 202, response.text

            for alias, device_id in [('atlas', 'sim-atlas-001'), ('nova', 'sim-nova-002')]:
                await submit(alias + ' status')
                plan = await pending('approval')
                assert plan['operation'] == 'device.status'
                assert plan['target_identity']['device_id'] == device_id
                assert plan['target_identity']['session_id'] == sid
                assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': True})).status_code == 200
                await settle()
                assert alias in str((await client.get(route)).json()['history'])
                jobs = (await client.get(route + '/device-jobs')).json()['jobs']
                assert jobs[-1]['device_id'] == device_id and jobs[-1]['session_id'] == sid
            await submit('device status')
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
            assert 'atlas is connected' in saved.text and 'nova is connected' in saved.text
            await submit('atlas status')
            plan = await pending('approval')
            fleet.set_connected('sim-atlas-001', False)
            await client.post(route + '/approvals/' + plan['id'], json={'approved': True})
            await settle()
            assert len(fleet.jobs) == 2
            assert (await client.post(route + '/approvals/' + plan['id'], json={'approved': True})).status_code in (404,409)
            await submit('take a photo with nova')
            plan = await pending('approval')
            assert plan['operation'] == 'device.image'
            live_messages = (await client.get(route)).json()['recorded_transcript']
            capture = live_messages[-1]
            assert capture['text'] == 'take a photo with nova' and capture['role'] == 'user'
            await client.post(route + '/approvals/' + plan['id'], json={'approved': True})
            await settle()
            conversation = '/v1/conversations/' + cid
            photo = (await client.get(conversation + '/device-jobs')).json()['jobs'][-1]
            assert photo['turn_id'] == capture['turn_id'] and photo['artifact'] is not None
            # Force the model context to drop the capture while the display keeps it.
            controller.memory.clear()
            await submit('hello again')
            await settle()
            live = (await client.get(route)).json()['recorded_transcript']
            assert capture in live and live[-2]['text'] == 'hello again'
            await client.delete(route)
            revision = (await client.get(conversation)).json()['revision']
            resumed = await client.post(conversation + '/resume', json={'expected_revision': revision})
            assert resumed.status_code == 200, resumed.text
            new_sid = resumed.json()['session_id']
            assert new_sid != sid
            assert (await client.get('/v1/sessions/' + new_sid)).json()['recorded_transcript'] == live
            assert (await client.get(conversation + '/device-jobs')).json()['jobs'][-1] == photo
            reopened = await client.get('/v1/conversations/' + cid + '/messages')
            assert reopened.status_code == 200
            assert 'atlas is connected' in reopened.text and 'nova is connected' in reopened.text
        for c in tuple(app.state.sessions.values()): await c.close()
        app.state.ssh_connections.close()
        app.state.conversations.store.close()
    asyncio.run(run())
