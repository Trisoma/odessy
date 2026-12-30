import asyncio
import copy
import json
import threading
import time
import uuid

import pytest

from odessy.devices.servo_controller import ServoController
from odessy.devices.servo_plan import expand_moves, plan_sequence, validate_moves
from odessy.devices.servo_simulation import EXAMPLE_CONFIG, ServoSimulationFleet, SimulatedPulseDriver
from odessy.devices.simulated import DeviceFixtureModel
from odessy.devices.raspfan import RaspFanServer
from odessy.devices.raspfan_controller import Request

MOVES = [{'direction': 'left', 'steps': 3}, {'direction': 'right', 'steps': 2}]


@pytest.fixture
def mount(tmp_path):
    (tmp_path / 'servo-config.json').write_text(json.dumps(EXAMPLE_CONFIG))
    driver = SimulatedPulseDriver()
    controller = ServoController(tmp_path, driver=driver, sleep=lambda _: None, boot_id='test-boot')
    controller.reference({'pan': 1500, 'tilt': 1500}, supervised=True)
    return controller, driver


def run(controller, moves=MOVES, **kwargs):
    return controller.run(uuid.uuid4().hex, moves, kwargs.pop('cancelled', lambda: False), **kwargs)


def test_exact_sequence_has_five_physical_commands(mount):
    controller, driver = mount
    state, result = run(controller)
    assert state == 'completed'
    assert expand_moves(MOVES) == result['directions'] == ['left', 'left', 'left', 'right', 'right']
    assert driver.pulses == [(17,1510),(17,1520),(17,1530),(17,1520),(17,1510)]
    assert result['completed_steps'] == 5 and result['position_kind'] == 'commanded, not measured'
    assert driver.off_count == 1 and result['pwm_off_confirmed']


@pytest.mark.parametrize('moves', [[], [{'direction':'north','steps':1}], [{'direction':'left','steps':True}],
    [{'direction':'left','steps':0}], [{'direction':'left','steps':-1}], [{'direction':'up','steps':1.5}],
    [{'direction':'right','steps':21}], [{'direction':'left','steps':1,'pin':17}],
    [{'direction':'left','steps':20}]*3])
def test_invalid_sequences_rejected(moves):
    with pytest.raises((ValueError,TypeError)):
        validate_moves(moves)


def test_cross_limit_then_come_back_rejects_whole_sequence(mount):
    controller, driver = mount
    with pytest.raises(ValueError, match='intermediate'):
        run(controller,[{'direction':'left','steps':6},{'direction':'right','steps':6}])
    assert not driver.pulses and driver.off_count == 0


def test_unknown_start_and_changed_calibration_require_reference(mount):
    controller, driver = mount
    other_boot = ServoController(controller.directory, driver=driver, boot_id='next-boot')
    with pytest.raises(ValueError, match='unknown'):
        run(other_boot)
    config = copy.deepcopy(EXAMPLE_CONFIG)
    config['revision'] = 'new-calibration'
    (controller.directory/'servo-config.json').write_text(json.dumps(config))
    with pytest.raises(ValueError, match='unknown'):
        run(controller)
    assert not driver.pulses


def test_duplicate_operation_does_not_replay(mount):
    controller, driver = mount
    identity = uuid.uuid4().hex
    controller.run(identity,MOVES,lambda:False)
    with pytest.raises(ValueError,match='Duplicate'):
        controller.run(identity,MOVES,lambda:False)
    assert len(driver.pulses) == 5


def test_cancel_after_two_steps_confirms_partial_progress_and_pwm_off(mount):
    controller, driver = mount
    state,result = run(controller,cancelled=lambda:len(driver.pulses)>=2)
    assert state == 'cancelled' and result['completed_steps'] == 2
    assert result['directions'] == ['left','left'] and result['position_known']
    assert driver.off_count == 1


def test_disconnect_invalidates_reference_and_stops_pwm(mount):
    controller, driver = mount
    state,result = run(controller,disconnected=lambda:len(driver.pulses)>=1)
    assert state == 'failed' and result['completed_steps'] == 1
    assert not result['position_known'] and driver.off_count == 1
    with pytest.raises(ValueError,match='unknown'):
        run(controller)
    assert len(driver.pulses) == 1


def test_mount_lock_rejects_second_chat_before_any_pulse(mount):
    controller, driver = mount
    with controller.locked():
        with pytest.raises(ValueError,match='busy'):
            run(controller)
    assert not driver.pulses


def test_failure_does_not_claim_position(mount):
    controller, driver = mount
    def fail(*_):
        raise RuntimeError('pulse outcome unknown')
    driver.set = fail
    state,result=run(controller)
    assert state == 'failed' and not result['position_known'] and driver.off_count == 1


def test_deadline_and_duration_are_checked_before_driving(mount):
    controller, driver = mount
    with pytest.raises(ValueError,match='deadline'):
        run(controller,deadline=time.time()+.01)
    config=copy.deepcopy(EXAMPLE_CONFIG)
    config['max_duration']=.1
    with pytest.raises(ValueError,match='duration'):
        plan_sequence(config,{'pan':1500,'tilt':1500},MOVES)
    assert not driver.pulses


def test_request_allows_only_ordered_moves():
    request={'version':1,'operation_id':uuid.uuid4().hex,'operation':'servo.move',
        'deadline':time.time()+20,'arguments':{'moves':MOVES}}
    assert Request.parse(request).arguments == {'moves':MOVES}
    request['arguments']['pulse']=1500
    with pytest.raises(ValueError):
        Request.parse(request)


def test_language_and_voice_transcript_produce_same_single_tool(tmp_path):
    fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
    try:
        model=DeviceFixtureModel(fleet)
        for text in ('Turn RaspFan left three small steps, then right two.',
                     'Turn RaspFan left 3 small steps, then right 2.'):
            request=model.propose(text)
            assert request.name=='servo.move' and request.arguments=={'device_id':'raspfan','moves':MOVES}
        assert model.propose('Turn left three small steps, then right two.').name=='user.ask'
    finally:
        fleet.close()


def test_approval_mismatch_and_changed_sequence_send_nothing(tmp_path):
    fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
    try:
        server=RaspFanServer(fleet,lambda:'session')
        def deny():
            raise PermissionError('Changed or denied approval')
        with pytest.raises(PermissionError):
            asyncio.run(server.call_tool('servo.move',{'device_id':'raspfan','moves':MOVES},before_dispatch=deny))
        assert not fleet.connection.sent and not fleet.driver.pulses
    finally:
        fleet.close()


def test_job_cancel_confirms_partial_progress(tmp_path):
    first_step = threading.Event()
    resume = threading.Event()

    def hold_step(_seconds):
        first_step.set()
        assert resume.wait(10), 'test did not release the simulated servo'

    async def scenario():
        fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
        fleet.connection.controller.sleep = hold_step
        server=RaspFanServer(fleet,lambda:'session')
        task=asyncio.create_task(server.call_tool('servo.move',{'device_id':'raspfan','moves':MOVES},before_dispatch=lambda:None))
        try:
            # Hold the first commanded step until the real service has sent the cancel.
            assert await asyncio.to_thread(first_step.wait, 5), 'servo did not start'
            fleet.service.cancel('session',fleet.jobs[-1].id)
            resume.set()
            await task
            job=fleet.jobs[-1]
            assert job.state=='cancelled' and job.result['completed_steps']==1
            assert job.result['pwm_off_confirmed'] and fleet.driver.off_count==1
        finally:
            resume.set()
            await asyncio.gather(task, return_exceptions=True)
            fleet.close()
    asyncio.run(scenario())


@pytest.mark.parametrize('mutation', ['deny','sequence','identity'])
def test_http_approval_binds_order_and_identity(tmp_path,monkeypatch,mutation):
    import httpx
    from odessy.devices.preview import create_preview_app
    monkeypatch.setenv('ODESSY_RUNTIME_ENGINE','legacy')
    monkeypatch.setenv('ODESSY_DEPLOYMENT','single')
    captured = []
    original_propose = DeviceFixtureModel.propose
    def capture_request(self, *args, **kwargs):
        request = original_propose(self, *args, **kwargs)
        captured.append(request)
        return request
    monkeypatch.setattr(DeviceFixtureModel, 'propose', capture_request)
    async def scenario():
        fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
        app=create_preview_app(tmp_path,'test',fleet=fleet)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                    headers={'Authorization':'Bearer test'}) as client:
                    sid=(await client.post('/v1/sessions')).json()['id']
                    route='/v1/sessions/'+sid
                    await client.post(route+'/turns',json={'text':'Turn RaspFan left three small steps, then right two.'})
                    for _ in range(500):
                        pending=app.state.sessions[sid].interactions.pending
                        plan=next((p for p in pending if p['kind']=='approval'),None)
                        if plan: break
                        await asyncio.sleep(.01)
                    assert plan and plan['operation']=='servo.move', (await client.get(route)).json()
                    assert plan['arguments']=={'device_id':'raspfan','moves':MOVES}
                    assert 'Left × 3, then right × 2' in plan['authoritative_prompt']
                    assert not fleet.connection.sent
                    if mutation=='identity':
                        fleet.connection.connection_id='changed'
                    elif mutation=='sequence':
                        captured[-1].arguments['moves'].reverse()
                    await client.post(route+'/approvals/'+plan['id'],json={'approved':mutation!='deny'})
                    await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                    assert not fleet.connection.sent and not fleet.driver.pulses
        finally:
            fleet.close()
    asyncio.run(scenario())


def test_chat_stop_waits_for_confirmed_partial_cancellation(tmp_path, monkeypatch):
    from odessy.devices.servo_simulation import SimulatedServoClient

    first_step = threading.Event()
    cancel_received = threading.Event()
    original_cancel = SimulatedServoClient.cancel

    def cancel(client, operation_id):
        original_cancel(client, operation_id)
        cancel_received.set()

    def hold_first_step(_seconds):
        first_step.set()
        assert cancel_received.wait(5), 'servo cancellation was not delivered'

    monkeypatch.setattr(SimulatedServoClient, 'cancel', cancel)

    async def scenario():
        fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
        try:
            fleet.connection.controller.sleep = hold_first_step
            server=RaspFanServer(fleet,lambda:'session')
            task=asyncio.create_task(server.call_tool('servo.move',{'device_id':'raspfan','moves':MOVES},before_dispatch=lambda:None))
            # Hold motion until the real cancellation path has reached the device.
            assert await asyncio.to_thread(first_step.wait, 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert fleet.jobs[-1].state=='cancelled'
            assert fleet.jobs[-1].result['pwm_off_confirmed']
            assert fleet.jobs[-1].result['completed_steps'] == 1
            assert len(fleet.driver.pulses) == 1
        finally:
            cancel_received.set()
            fleet.close()
    asyncio.run(scenario())


def test_adapter_disconnect_after_servo_dispatch_is_unconfirmed(tmp_path):
    from odessy.devices.servo_simulation import SimulatedServoClient
    class Dropped(SimulatedServoClient):
        async def receive(self,timeout):
            raise ConnectionError('SSH dropped after sending')
    fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
    fleet.client_factory=Dropped
    try:
        server=RaspFanServer(fleet,lambda:'session')
        response=asyncio.run(server.call_tool('servo.move',{'device_id':'raspfan','moves':MOVES},before_dispatch=lambda:None))
        assert response.structured_content['state']=='unconfirmed'
        assert len(fleet.connection.sent)==1
        assert len(fleet.driver.pulses)<5
        with pytest.raises(ValueError,match='unknown'):
            run(fleet.connection.controller)
    finally:
        fleet.close()

@pytest.mark.parametrize('input_mode',['typed','voice'])
def test_transcript_and_typed_chat_approval_result_and_saved_history(tmp_path,monkeypatch,input_mode):
    import httpx
    from odessy.application.desktop_voice import DesktopVoice
    from odessy.devices.preview import create_preview_app
    monkeypatch.setenv('ODESSY_RUNTIME_ENGINE','legacy')
    monkeypatch.setenv('ODESSY_DEPLOYMENT','single')
    text='Turn RaspFan left three small steps, then right two.'
    class Audio:
        async def start(self): pass
        async def finish(self): return text
        async def speak(self,text): pass
        async def cancel(self): pass
        async def close(self): pass
    async def scenario():
        fleet=ServoSimulationFleet(tmp_path/'jobs.sqlite',tmp_path/'mount')
        voice=DesktopVoice(Audio,host='fixture microphone (no live audio)')
        app=create_preview_app(tmp_path,'test',fleet=fleet,desktop_voice=voice)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                    headers={'Authorization':'Bearer test'}) as client:
                    created=(await client.post('/v1/sessions')).json()
                    sid=created['id']; route='/v1/sessions/'+sid
                    if input_mode=='voice':
                        capture=(await client.post(route+'/voice',json={'action':'start_capture'})).json()
                        response=await client.post(route+'/voice',json={'action':'finish_capture','capture_id':capture['capture_id']})
                        assert response.status_code==200,response.text
                    else:
                        await client.post(route+'/turns',json={'text':text})
                    for _ in range(500):
                        plan=next((p for p in app.state.sessions[sid].interactions.pending if p['kind']=='approval'),None)
                        if plan: break
                        await asyncio.sleep(.01)
                    assert plan and plan['arguments']=={'device_id':'raspfan','moves':MOVES}
                    assert plan['target_identity']['simulated'] is True
                    assert not fleet.connection.sent
                    await client.post(route+'/approvals/'+plan['id'],json={'approved':True})
                    await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                    snap=(await client.get(route)).json(); cid=snap['conversation_id']
                    assert 'Confirmed 5 steps' in snap['history'][-1]['assistant']
                    assert len(fleet.connection.sent)==1
                    assert fleet.jobs[-1].result['directions']==['left','left','left','right','right']
                    if input_mode=='voice':
                        assert any(e['type']=='voice_transcript' and e['data']['text']==text for e in snap['events'])
                    await client.delete(route)
                    saved=(await client.get('/v1/conversations/'+cid)).json()
                    response=await client.post('/v1/conversations/'+cid+'/resume',json={'expected_revision':saved['revision']})
                    assert response.status_code==200,response.text
                    jobs=(await client.get('/v1/conversations/'+cid+'/device-jobs')).json()['jobs']
                    assert len(jobs)==1 and jobs[0]['result']['completed_steps']==5
                    assert len(fleet.connection.sent)==1
        finally:
            await voice.close()
            fleet.close()
    asyncio.run(scenario())
