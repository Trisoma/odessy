"""Authenticated, session-bound desktop voice route regressions."""
import asyncio

import httpx

from odessy.application.api import create_app
from odessy.application.desktop_voice import DesktopVoice
from odessy.application.session import SessionController
from odessy.runtime.types import AgentTurnResult


class Audio:
    async def start(self):
        pass

    async def cancel(self):
        pass

    async def close(self):
        pass


def session():
    return SessionController(model_factory=lambda _: object(),
                             agent_factory=lambda *args, **kwargs: object(),
                             profiles={'local': {}})


def test_voice_routes_require_authentication_and_bind_capture_to_session():
    async def run():
        voice = DesktopVoice(Audio, host='local-test')
        app = create_app(session, token='fixture-token', desktop_voice=voice)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://test') as client:
            assert (await client.get('/v1/sessions/example/voice')).status_code == 401
            client.headers['Authorization'] = 'Bearer fixture-token'
            first = (await client.post('/v1/sessions')).json()['id']
            second = (await client.post('/v1/sessions')).json()['id']
            path = f'/v1/sessions/{first}/voice'
            capture = await client.post(path, json={'action': 'start_capture'})
            assert capture.status_code == 200
            capture_id = capture.json()['capture_id']
            assert capture_id
            denied = await client.post(f'/v1/sessions/{second}/voice',
                                       json={'action': 'start_capture'})
            assert denied.status_code == 409
            stale = await client.post(path, json={'action': 'cancel_capture',
                                                  'capture_id': 'wrong'})
            assert stale.status_code == 410
            cancelled = await client.post(path, json={'action': 'cancel_capture',
                                                      'capture_id': capture_id})
            assert cancelled.status_code == 200
            assert cancelled.json()['state'] == 'idle'
            await client.delete(f'/v1/sessions/{first}')
            await client.delete(f'/v1/sessions/{second}')
        await voice.close()

    asyncio.run(run())


def test_spoken_turn_reports_failure_before_controller_entry():
    from odessy.application.desktop_voice import VoiceError
    class Captured(Audio):
        async def finish(self): return 'hello'
    class RejectedVoice(DesktopVoice):
        async def run_spoken(self, controller, run_turn):
            raise VoiceError('Voice is unavailable')
    async def run():
        voice = RejectedVoice(Captured, host='fixture')
        app = create_app(session, token='fixture-token', desktop_voice=voice)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                headers={'Authorization': 'Bearer fixture-token'}) as client:
            sid = (await client.post('/v1/sessions')).json()['id']
            path = f'/v1/sessions/{sid}'
            capture = (await client.post(path + '/voice', json={'action':'start_capture'})).json()
            result = await client.post(path + '/voice', json={'action':'finish_capture', 'capture_id':capture['capture_id']})
            assert result.status_code == 200
            await asyncio.sleep(.01)
            state = (await client.get(path)).json()
            assert any(event['type'] == 'error' for event in state['events'])
            assert not state['history']
            await client.delete(path)
        await voice.close()
    asyncio.run(run())


def test_rejected_typed_turn_does_not_interrupt_wake_reply():
    class WakeVoice:
        wake = object()
        owner = None

        def __init__(self):
            self.typed_changes = []

        async def typed(self, controller, active):
            self.typed_changes.append(active)

    async def run():
        controller = session()
        entered, release = asyncio.Event(), asyncio.Event()
        voice = WakeVoice()
        app = create_app(lambda: controller, token='fixture-token', desktop_voice=voice)

        async def held_turn(*args, **kwargs):
            entered.set()
            await release.wait()
            return AgentTurnResult('Reply from the accepted turn', [])

        controller.run_turn = held_turn
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                headers={'Authorization': 'Bearer fixture-token'}) as client:
            sid = (await client.post('/v1/sessions')).json()['id']
            voice.owner = sid
            path = f'/v1/sessions/{sid}'
            assert (await client.post(path + '/turns', json={'text': 'First'})).status_code == 202
            task = app.state.turn_tasks[sid]
            try:
                await asyncio.wait_for(entered.wait(), 5)
                prior = list(voice.typed_changes)
                assert (await client.post(path + '/turns', json={'text': 'Do not interrupt'})).status_code == 409
                assert voice.typed_changes == prior
            finally:
                release.set()
                await asyncio.wait_for(task, 5)

    asyncio.run(run())
