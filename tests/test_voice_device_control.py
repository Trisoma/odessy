"""Exercise the ordinary desktop service with fixture SSH and the real wake session."""
from __future__ import annotations

import asyncio
import base64
import json
from contextlib import aclosing
from dataclasses import replace

import httpx
import pytest

from odessy.application.desktop_voice import DesktopVoice
from odessy.application.serve import create_desktop_app
from odessy.devices.hardware import HardwareFleet
from odessy.devices.job_simulator import fixture_png
from odessy.devices.raspfan import SshControllerClient
from odessy.devices.servo_controller import ServoController
from odessy.devices.servo_simulation import EXAMPLE_CONFIG, SimulatedPulseDriver
from odessy.runtime.types import FinalResponse, ToolRequest
from odessy.ssh.identity import SshHost, SshIdentity
from test_cloud_model import QueuedOpenAI, openai_reply
from test_ssh_connections_api import FakeMonitor, identity
from test_wake_session import Harness, SILENCE, SPEECH, WAKE

PHOTO_QUESTION = 'What is in that photo?'

PHOTO = 'Take a photo with Desk Camera.'
LEFT = 'Turn Desk Camera left one small step.'
NOD = 'Desk Camera, nod twice.'
LEFT_ZH = '请让 Desk Camera 向左移动一小步。'
NOD_ES = 'Por favor, haz que Desk Camera asienta dos veces.'
APPROVALS = {
    PHOTO: ('device.image', {}),
    LEFT: ('servo.move', {'moves': [{'direction': 'left', 'steps': 1}]}),
    NOD: ('servo.gesture', {'gesture': 'nod', 'repeats': 2}),
}


class DeviceModel:
    model = 'scripted voice-device test'

    def __init__(self):
        self.lookups = []
        self.attempt_retry = False
        self.resolved = None
        self.photo_reads = []

    def propose(self, text, **_):
        if text == PHOTO_QUESTION:
            return ToolRequest('device.photo', {})
        alias = next((name for name in ('Shelf Camera', 'Other Camera', 'Missing Camera')
                      if name in text), 'Desk Camera')
        self.lookups.append(alias)
        return ToolRequest('device.lookup', {'alias': alias})

    def respond_to_observation(self, text, observation):
        result = observation.result
        if observation.request.name == 'device.photo':
            from odessy.devices.photos import observation_photo
            photo = observation_photo(observation)
            self.photo_reads.append((result, photo.image if photo else None))
            return FinalResponse('Answered the saved photo question.')
        if observation.request.name == 'device.lookup':
            if result.get('status') == 'ok':
                self.resolved = result['device_id']
            # A scripted adversarial choice still cannot dispatch against a stale ID.
            key = {LEFT_ZH: LEFT, NOD_ES: NOD}.get(text, text)
            name, args = APPROVALS.get(key, APPROVALS[PHOTO])
            if self.resolved:
                return ToolRequest(name, {'device_id': self.resolved, **args})
        if result.get('state') == 'unconfirmed' and self.attempt_retry:
            self.attempt_retry = False
            return ToolRequest(observation.request.name, dict(observation.request.arguments))
        return FinalResponse({
            LEFT_ZH: '已收到设备的操作结果。',
            NOD_ES: 'Ya tengo el resultado del dispositivo.',
        }.get(text, 'Scripted interpretation of the result.'))


class ControllerFixture:
    def __init__(self, root):
        root.mkdir()
        (root / 'servo-config.json').write_text(json.dumps(EXAMPLE_CONFIG), encoding='utf-8')
        self.driver = SimulatedPulseDriver()
        self.controller = ServoController(root, driver=self.driver, boot_id='voice-fixture', sleep=lambda _: None)
        self.controller.reference({'pan': 1500, 'tilt': 1500}, supervised=True)
        self.sent = []
        self.settled = []
        self.links = {}
        self.photo = True
        self.motion = True
        self.drop = False

    def client(self, connection, *, preflight):
        fixture = self
        self.links[connection.connection_id] = connection

        class Client(SshControllerClient):
            async def open(self, expected):
                if self.binding() != expected:
                    raise PermissionError('Fixture connection changed')

            def send(self, request):
                self.request = request
                if request['operation'] != 'controller.capabilities':
                    fixture.sent.append((connection.host.alias, request))

            async def receive(self, timeout):
                request = self.request
                operation, identifier, args = (request[key] for key in ('operation', 'operation_id', 'arguments'))
                wire_image = None
                outcome = 'completed'
                if operation == 'controller.capabilities':
                    result = {'status': True, 'photo': fixture.photo, 'motion': fixture.motion}
                elif fixture.drop:
                    raise ConnectionError('Fixture transport dropped after send')
                elif operation == 'camera.capture':
                    result = {'simulated': True}
                    wire_image = base64.b64encode(fixture_png()).decode('ascii')
                elif operation == 'servo.move':
                    outcome, result = fixture.controller.run(identifier, args['moves'], lambda: False)
                elif operation == 'servo.gesture':
                    outcome, result = fixture.controller.gesture(identifier, args, lambda: False)
                else:
                    result = {'hostname': 'fixture'}
                fixture.settled.append(identifier)
                return {'version': 1, 'operation_id': identifier, 'operation': operation,
                        'outcome': outcome, 'result': result, 'image_b64': wire_image}

            async def close(self):
                pass

        return Client(connection, preflight=preflight)


class RecordedWake:
    def __init__(self, text, speak):
        self.harness = Harness([WAKE, *([SPEECH] * 6), *([SILENCE] * 6)], transcripts=[text])
        self.speak = speak
        self.task = None
        self.timing = None

    def make_wake(self, **options):
        self.session = self.harness.build()
        self.session.run_turn = options['submit_voice']
        self.session.speak = self.speak
        self.session.options = replace(self.session.options, settling_ms=0)
        return self

    async def start(self):
        self.task = asyncio.create_task(self.session.run())
        return True

    async def aclose(self, **_):
        await self.session.aclose(preserve_turn=True)
        if self.task is not None:
            await asyncio.gather(self.task, return_exceptions=True)

    async def close(self):
        pass

    async def set_typed_turn(self, active):
        self.session.set_utterance_admission(not active)


def isolate(monkeypatch, tmp_path):
    for key, value in {'ODESSY_CONFIG_FILE': str(tmp_path / 'odessy.env'),
                       'ODESSY_COLLABORATION_FILE': str(tmp_path / 'peers.toml'),
                       'ODESSY_RUNTIME_ENGINE': 'legacy', 'ODESSY_DEPLOYMENT': 'single',
                       'ODESSY_USAGE_HISTORY': 'off'}.items():
        monkeypatch.setenv(key, value)

    def host(alias, *, port=None, **_):
        return SshHost(alias, alias.split('@')[-1], 'tester', port or 22)

    def inspected(alias, **kwargs):
        resolved = host(alias, **kwargs)
        return {**identity(), 'alias': alias, 'hostname': resolved.hostname, 'port': resolved.port,
                'known_fingerprints': ['SHA256:fixture']}

    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias', inspected)
    monkeypatch.setattr('odessy.application.ssh_connections.resolve_host', host)
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
                        lambda *args, **kwargs: {'ok': True})
    monkeypatch.setattr('odessy.ssh.identity.read_identity', lambda host, **_: SshIdentity(
        host, (('ssh-ed25519', 'SHA256:fixture'),), public_keys=(('ssh-ed25519', 'fixture'),)))


async def request(client, method, path, **kwargs):
    response = await client.request(method, path, **kwargs)
    assert response.is_success, response.text
    return response.json() if response.content else None


async def connect(client, host, name):
    return (await request(client, 'POST', '/v1/ssh/connect', json={
        'target': host, 'display_name': name,
    }))['target']['host_id']


async def enable(client, host_id):
    return (await request(client, 'POST', '/v1/ssh/hardware', json={
        'host_id': host_id, 'confirmed': True,
    }))['devices']


@pytest.mark.parametrize('case', ['happy', 'denial', 'revoke', 'reconnect', 'identity', 'drop', 'unsupported', 'names'])
def test_voice_devices(tmp_path, monkeypatch, case):
    isolate(monkeypatch, tmp_path)

    async def scenario():
        fixture = ControllerFixture(tmp_path / 'mount')
        if case == 'unsupported':
            fixture.photo = False
        model = DeviceModel()
        model.attempt_retry = case == 'drop'
        spoken = []
        spoke = asyncio.Event()
        wake_adapters = []
        queued_text = PHOTO

        async def speak(text):
            spoken.append((text, list(fixture.settled), len(fixture.sent)))
            spoke.set()

        def audio():
            adapter = RecordedWake(queued_text, speak)
            wake_adapters.append(adapter)
            return adapter

        voice = DesktopVoice(audio, host='fixture audio')
        fleet = HardwareFleet(tmp_path / 'jobs.sqlite', client_factory=fixture.client, simulated=True)
        workspace = tmp_path / 'workspace'
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        app = create_desktop_app(workspace=workspace, token='fixture', model=model,
                                 desktop_voice=voice, hardware=fleet, monitoring=FakeMonitor())
        try:
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url='http://test',
                    headers={'Authorization': 'Bearer fixture'}) as client:
                assert (await client.get('/v1/ssh/hardware', headers={'Authorization': 'bad'})).status_code == 401
                host_id = await connect(client, 'tester@one.test', 'Desk Camera')
                assert (await client.post('/v1/ssh/hardware', json={'host_id': host_id})).status_code == 400
                desk, = await enable(client, host_id)
                assert desk['alias'] == 'Desk Camera'
                sid = (await request(client, 'POST', '/v1/sessions', json={'runtime': 'legacy'}))['id']
                route = f'/v1/sessions/{sid}'
                c = app.state.sessions[sid]
                # Checkpoint capture is unrelated to external device jobs.
                c._breakpoint_hook = None

                async def wake(text):
                    nonlocal queued_text
                    queued_text = text
                    await request(client, 'POST', route + '/voice', json={'action': 'enable_wake'})

                async def stop_wake():
                    await request(client, 'POST', route + '/voice', json={'action': 'disable_wake'})

                async def typed(text):
                    await request(client, 'POST', route + '/turns', json={'text': text})

                async def finish_turn():
                    await asyncio.gather(*tuple(app.state.turn_tasks.values()))

                async def approve(approval, yes=True):
                    await request(client, 'POST', route + '/approvals/' + approval['id'], json={'approved': yes})

                def cursor():
                    return c.events[-1]['id'] if c.events else 0

                async def event_after(after, *types):
                    async def next_event():
                        async with aclosing(c.subscribe(after_id=after)) as events:
                            async for event in events:
                                if event['type'] in types or event['type'] in {'result', 'error', 'stopped'}:
                                    return event
                        raise AssertionError('session closed before emitting ' + str(types))

                    try:
                        return await asyncio.wait_for(next_event(), timeout=90)
                    except asyncio.TimeoutError:
                        pytest.fail(f'No {types} event after {after}: {c.public_snapshot()["events"][-15:]}')

                async def typed_approval(text):
                    after = cursor()
                    await typed(text)
                    event = await event_after(after, 'approval_required')
                    assert event['type'] == 'approval_required', event
                    approval, = c.interactions.pending
                    assert approval['id'] == event['data']['id']
                    return approval

                if case == 'names':
                    second = await connect(client, 'tester@two.test', 'Other Camera')
                    devices = await enable(client, second)
                    other = next(device for device in devices if device['id'] != desk['id'])
                    approval = await typed_approval('Take a photo with Other Camera.')
                    assert approval['arguments']['device_id'] == other['id']
                    await approve(approval, False)
                    await finish_turn()
                    await typed('Take a photo with Missing Camera.')
                    await finish_turn()
                    assert not c.interactions.pending and not fixture.sent
                    alias_route = '/v1/ssh/hardware/' + other['id']
                    await request(client, 'PATCH', alias_route, json={'alias': 'Desk Camera'})
                    await typed(PHOTO)
                    await finish_turn()
                    assert not c.interactions.pending and not fixture.sent
                    devices = (await request(client, 'PATCH', alias_route,
                                             json={'alias': 'Shelf Camera'}))['devices']
                    assert next(d for d in devices if d['alias'] == 'Shelf Camera')['id'] == other['id']
                    approval = await typed_approval('Take a photo with Shelf Camera.')
                    assert approval['target_identity']['alias'] == 'Shelf Camera'
                    await approve(approval)
                    await finish_turn()
                    assert [host for host, _ in fixture.sent] == ['tester@two.test']
                    approval = await typed_approval(PHOTO)
                    assert approval['arguments']['device_id'] == desk['id']
                    await approve(approval)
                    await finish_turn()
                    assert [host for host, _ in fixture.sent] == ['tester@two.test', 'tester@one.test']
                    removed = await request(client, 'DELETE', '/v1/ssh/target/' + second)
                    assert [row['host_id'] for row in removed['targets']] == [host_id]
                    await typed('Take a photo with Shelf Camera.')
                    await finish_turn()
                    assert not c.interactions.pending and len(fixture.sent) == 2
                    approval = await typed_approval(PHOTO)
                    await approve(approval)
                    await finish_turn()
                    assert [host for host, _ in fixture.sent] == [
                        'tester@two.test', 'tester@one.test', 'tester@one.test']
                    return

                voice_inputs = (PHOTO, LEFT_ZH, NOD_ES) if case == 'happy' else (PHOTO,)
                for text in voice_inputs:
                    before = len(fixture.sent)
                    after = cursor()
                    spoke.clear()
                    await wake(text)
                    event = await event_after(after, 'approval_required')
                    if case == 'unsupported':
                        assert event['type'] == 'error', event
                        assert event['data']['error_type'] == 'PermissionError', event
                        assert 'does not have that capability enabled' in event['data']['message']
                        await finish_turn()
                        assert wake_adapters[-1].harness.transcribed
                        assert not c.interactions.pending and not fixture.sent
                        await stop_wake()
                        return
                    assert event['type'] == 'approval_required', event
                    ready = await event_after(event['id'], 'interaction_ready')
                    assert ready['type'] == 'interaction_ready' and ready['data']['id'] == event['data']['id'], ready
                    approval, = c.interactions.pending
                    assert approval['id'] == event['data']['id'] and approval['ready']
                    operation, args = APPROVALS[{LEFT_ZH: LEFT, NOD_ES: NOD}.get(text, text)]
                    assert approval['operation'] == operation
                    assert approval['arguments'] == {'device_id': desk['id'], **args}
                    target = approval['target_identity']
                    assert target['alias'] == 'Desk Camera' and target['session_id'] == sid
                    assert target['fingerprint'] == 'SHA256:fixture' and target['generation'] == 1
                    assert len(fixture.sent) == before and len(spoken) == before
                    if case == 'revoke':
                        await request(client, 'DELETE', '/v1/ssh/hardware/' + desk['id'])
                    elif case == 'reconnect':
                        reconnect = await client.post('/v1/ssh/connect', json={'target': 'tester@one.test'})
                        assert reconnect.status_code == 409
                        refreshed, = await enable(client, host_id)
                        assert refreshed['id'] == desk['id']
                    elif case == 'identity':
                        fixture.links[target['connection_id']].fingerprint = 'SHA256:changed'
                    elif case == 'drop':
                        fixture.drop = True
                    await approve(approval, case != 'denial')
                    if case in {'denial', 'revoke', 'reconnect', 'identity'}:
                        await finish_turn()
                        assert not fixture.sent
                        await stop_wake()
                        if case == 'reconnect':
                            restored, = await enable(client, await connect(client, 'tester@one.test', 'Desk Camera'))
                            assert restored['id'] == desk['id']
                        return
                    try:
                        await asyncio.wait_for(spoke.wait(), timeout=12)
                    except asyncio.TimeoutError:
                        snapshot = await request(client, 'GET', route)
                        pytest.fail(str((snapshot['events'][-15:], wake_adapters[-1].harness.statuses, fixture.sent)))
                    await stop_wake()
                    assert len(spoken) > before
                    assert len(fixture.sent) == before + 1
                    assert fixture.sent[-1][1]['arguments'] == args
                    assert wake_adapters[-1].harness.transcribed
                    if case == 'drop':
                        assert 'could not confirm' in spoken[-1][0] and 'did not retry' in spoken[-1][0]
                        jobs = (await request(client, 'GET', route + '/device-jobs'))['jobs']
                        assert len(jobs) == 1 and jobs[0]['state'] == 'unconfirmed'
                        return
                    assert fixture.sent[-1][1]['operation_id'] in spoken[-1][1]
                    assert 'Desk Camera' in spoken[-1][0]

                snapshot = await request(client, 'GET', route)
                assert [e['data']['text'] for e in snapshot['events'] if e['type'] == 'voice_transcript'] == list(voice_inputs)
                transcript = [e['data'] for e in snapshot['events']
                              if e['type'] == 'transcript' and e['data']['role'] == 'user']
                assert [(e['text'], e['language']) for e in transcript] == list(zip(voice_inputs, ('en', 'zh', 'es')))
                assert '已完成所请求的动作' in spoken[1][0]
                assert 'completó el movimiento solicitado' in spoken[2][0]
                cid = snapshot['conversation_id']
                await request(client, 'DELETE', route)
                conversation = '/v1/conversations/' + cid
                saved = await request(client, 'GET', conversation)
                reopened = await request(client, 'POST', conversation + '/resume',
                                         json={'expected_revision': saved['revision']})
                jobs = (await request(client, 'GET', conversation + '/device-jobs'))['jobs']
                assert len(fixture.sent) == len(jobs) == 3
                records = {job['operation']: job for job in jobs}
                photo = records['device.image']
                image = await client.get(f"{conversation}/device-jobs/{photo['id']}/artifacts/{photo['artifact']['artifact_id']}")
                assert image.content == fixture_png()
                assert records['servo.gesture']['result']['completed_repeats'] == 2
                assert records['servo.move']['result']['pwm_off_confirmed']
                assert app.state.sessions[reopened['session_id']]._last_confident_language == 'es'
                resumed_route = '/v1/sessions/' + reopened['session_id']
                await request(client, 'POST', resumed_route + '/turns', json={'text': PHOTO_QUESTION})
                await finish_turn()
                assert len(model.photo_reads) == 1
                result, pixels = model.photo_reads[0]
                assert result['photo_job_id'] == photo['id'] and pixels == fixture_png()
                assert len(fixture.sent) == 3

                await request(client, 'DELETE', resumed_route)
                foreign = await request(client, 'POST', '/v1/sessions', json={'runtime': 'legacy'})
                foreign_route = '/v1/sessions/' + foreign['id']
                await request(client, 'POST', foreign_route + '/turns', json={'text': PHOTO_QUESTION})
                await finish_turn()
                assert model.photo_reads[1][0]['status'] == 'not_found'
                assert model.photo_reads[1][1] is None
                assert len(fixture.sent) == 3
        finally:
            await voice.close()
            fleet.close()

    asyncio.run(scenario())


def test_cloud_photo_grounding_in_reopened_chat(tmp_path, monkeypatch):
    from odessy.devices.jobs import DeviceJob, DeviceReport

    isolate(monkeypatch, tmp_path)

    async def scenario():
        model = QueuedOpenAI([])
        workspace = tmp_path / 'workspace'
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        fleet = HardwareFleet(tmp_path / 'jobs.sqlite', simulated=True)
        model.replies = [openai_reply('Ready.')]
        app = create_desktop_app(workspace=workspace, token='fixture', model=model,
                                 hardware=fleet, monitoring=FakeMonitor())
        try:
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url='http://test',
                    headers={'Authorization': 'Bearer fixture'}) as client:
                sid = (await request(client, 'POST', '/v1/sessions', json={'runtime': 'legacy'}))['id']
                route = '/v1/sessions/' + sid
                await request(client, 'POST', route + '/turns', json={'text': 'I will ask about a photo.'})
                await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                cid = (await request(client, 'GET', route))['conversation_id']
                photo = DeviceJob('saved-image', sid, 'device-1', 'camera', 1, 'device.image', conversation_id=cid)
                fleet.service.admit(photo)
                fleet.service.dispatch(sid, photo.id)
                image = fixture_png()
                fleet.service.report(photo.device_id, DeviceReport(photo.id, sid, photo.device_id, 1,
                                                                   'completed', image=image))
                await request(client, 'DELETE', route)
                conversation = '/v1/conversations/' + cid
                saved = await request(client, 'GET', conversation)
                reopened = await request(client, 'POST', conversation + '/resume',
                                         json={'expected_revision': saved['revision']})
                model.replies = [
                    openai_reply(calls=[('wrong-alias', 'device__photo', {'alias': 'RaspFan'})]),
                    openai_reply(calls=[('latest', 'device__photo', {})]),
                    openai_reply('I can see the fixture image.'),
                ]
                resumed_route = '/v1/sessions/' + reopened['session_id']
                await request(client, 'POST', resumed_route + '/turns', json={'text': PHOTO_QUESTION})
                await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                _, failed_filter, with_photo = model.payloads[-3:]
                mismatch = next(m for m in failed_filter['messages'] if m.get('tool_call_id') == 'wrong-alias')
                result = json.loads(mismatch['content'])
                assert result['status'] == 'alias_not_found' and result['saved_photo_aliases'] == ['camera']
                messages = with_photo['messages']
                assert any(m['role'] == 'user' and m['content'] == 'I will ask about a photo.' for m in messages)
                assert any(isinstance(m['content'], list) and m['content'] == [
                    {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + base64.b64encode(image).decode('ascii')}}
                ] for m in messages)
                assert [job.id for job in fleet.service.list_jobs()] == [photo.id]
        finally:
            fleet.close()

    asyncio.run(scenario())


def test_motion_readiness_updates_after_recheck(tmp_path, monkeypatch):
    isolate(monkeypatch, tmp_path)

    async def scenario():
        fixture = ControllerFixture(tmp_path / 'mount')
        fixture.motion = False
        workspace = tmp_path / 'workspace'
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        fleet = HardwareFleet(tmp_path / 'jobs.sqlite', client_factory=fixture.client, simulated=True)
        model = DeviceModel()
        app = create_desktop_app(workspace=workspace, token='fixture', model=model,
                                 hardware=fleet, monitoring=FakeMonitor())
        try:
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url='http://test',
                    headers={'Authorization': 'Bearer fixture'}) as client:
                host_id = await connect(client, 'tester@one.test', 'Desk Camera')
                device, = await enable(client, host_id)
                server = fleet.server_factory(fleet, lambda: 'session', turn_id=lambda: 'turn')
                lookup = await server.call_tool('device.lookup', {'alias': 'Desk Camera'})
                assert lookup.structured_content['motion_ready'] is False
                assert 'this Pi boot' in lookup.structured_content['motion_unavailable_reason']
                args = {'device_id': device['id'], 'gesture': 'nod', 'repeats': 1}
                with pytest.raises(PermissionError, match='Recheck capabilities'):
                    server.operation_identity('servo.gesture', args)
                assert fixture.sent == []
                fixture.motion = True
                device, = await enable(client, host_id)
                lookup = await server.call_tool('device.lookup', {'alias': 'Desk Camera'})
                assert lookup.structured_content['motion_ready'] is True
                assert 'motion_unavailable_reason' not in lookup.structured_content
                assert server.operation_identity('servo.gesture', args)['generation'] == 2
                assert fixture.sent == []
        finally:
            fleet.close()

    asyncio.run(scenario())


def test_spoken_device_result_without_translation_does_not_fail():
    from types import SimpleNamespace
    from odessy.devices.hardware import spoken_job_outcome
    from odessy.runtime.types import ToolObservation

    observation = ToolObservation(
        ToolRequest('device.image', {'alias': 'Desk Camera'}),
        {'generation': 1, 'id': 'job-1', 'alias': 'Desk Camera', 'state': 'completed'},
    )
    result = SimpleNamespace(tool_observations=[observation])
    assert spoken_job_outcome(result, language='ja') == 'Desk Camera took a photo. You can see it in chat.'
