"""Worker 1: session ownership while existing collaboration workers are held."""
import asyncio
from contextlib import aclosing
from types import SimpleNamespace

import httpx
import pytest

from odessy.application.api import create_app
from odessy.application.desktop_voice import DesktopVoice
from odessy.application.session import SessionController
from odessy.collaboration.jobs import JobManager
from odessy.runtime.types import AgentTurnResult

WAIT = 5


class WakeAudio:
    def make_wake(self, **callbacks):
        self.submit = callbacks['submit_voice']
        self.stop = callbacks['stop_turn']
        self.status = callbacks['report_status']
        return self

    async def start(self):
        return True

    async def set_typed_turn(self, active):
        pass

    def stop_speaking(self):
        self.playback_stopped = True

    async def aclose(self, *, preserve_turn):
        pass

    async def close(self):
        pass


async def event(controller, kind, *, after=0):
    async def select():
        async with aclosing(controller.subscribe(after)) as stream:
            async for entry in stream:
                if entry['type'] == kind:
                    return entry
    return (await asyncio.wait_for(select(), WAIT))['data']


@pytest.mark.anyio
@pytest.mark.parametrize('iteration', range(10))
async def test_typed_and_wake_turns_finish_while_an_approved_job_is_held(tmp_path, iteration):
    started, release = {}, {}
    for name in ('reader', 'other'):
        (tmp_path / name).mkdir()
        started[name], release[name] = asyncio.Event(), asyncio.Event()

    async def run_worker(command, *, cwd, **kwargs):
        started[cwd.name].set()
        await release[cwd.name].wait()
        return {'returncode': 0, 'output': '{"type":"result","result":"Build log finding"}'}

    profiles = {name: SimpleNamespace(name=name, adapter='codex', model='test', provider='openai',
                    host=None, workspace=str(tmp_path / name), command=(), credential_env=None,
                    allowed_modes=('advice',), capabilities=('delegate',)) for name in started}
    jobs = JobManager(profiles, runner=run_worker)
    foreground_started = asyncio.Event()

    class Agent:
        async def run_turn(self, text, **kwargs):
            if text in ('interrupted', 'foreground stop'):
                foreground_started.set()
                await asyncio.Future()
            return AgentTurnResult('answer: ' + text, [])

    audio = WakeAudio()
    voice = DesktopVoice(lambda: audio, host='fixture')
    controller = SessionController(model_factory=lambda _: object(), agent_factory=lambda *a, **kw: Agent(),
                                   profiles={'current': {}}, jobs=jobs)
    jobs.event_sink = lambda data: controller.emit('job', data)
    app = create_app(lambda: controller, desktop_voice=voice, jobs=jobs, token='test')

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url='http://test', headers={'Authorization': 'Bearer test'}) as client:
        sid = (await client.post('/v1/sessions')).json()['id']
        base = f'/v1/sessions/{sid}'

        async def post(path, **values):
            response = await client.post(base + path, json=values)
            assert response.is_success, response.text
            return response.json()

        async def start_job(name):
            cursor = controller.events[-1]['id'] if controller.events else 0
            request = asyncio.create_task(post('/jobs', participant=name, task='Read the build log'))
            try:
                prompt = await event(controller, 'approval_required', after=cursor)
                await post(f'/approvals/{prompt["id"]}', approved=True)
                accepted = await asyncio.wait_for(request, WAIT)
                await asyncio.wait_for(started[name].wait(), WAIT)
                return accepted['job_id']
            finally:
                if not request.done():
                    request.cancel()
                    await asyncio.gather(request, return_exceptions=True)

        first = await start_job('reader')
        await post('/voice', action='enable_wake')
        cursor = controller.events[-1]['id']
        await post('/turns', text='typed follow-up')
        result = await event(controller, 'result', after=cursor)
        assert result['final_text'] == 'answer: typed follow-up'
        typed_task = app.state.turn_tasks.get(sid)
        if typed_task is not None:
            await asyncio.wait_for(typed_task, WAIT)
        assert await asyncio.wait_for(audio.submit('spoken follow-up', asyncio.Event(), None), WAIT) == 'answer: spoken follow-up'
        assert jobs.get(first)['state'] == 'running' and not release['reader'].is_set()

        wake_stop = asyncio.Event()
        interrupted = asyncio.create_task(audio.submit('interrupted', wake_stop, None))
        await asyncio.wait_for(foreground_started.wait(), WAIT)
        await post('/voice', action='stop_playback')
        assert audio.playback_stopped and not interrupted.done() and not wake_stop.is_set()
        wake_stop.set()
        assert await asyncio.wait_for(interrupted, WAIT) == ''
        assert jobs.get(first)['state'] == 'running'

        await post('/voice', action='disable_wake')
        second = await start_job('other')
        foreground_started.clear()
        await post('/turns', text='foreground stop')
        await asyncio.wait_for(foreground_started.wait(), WAIT)
        assert (await post('/stop'))['execution'] == 'stopped'
        assert [jobs.get(job)['state'] for job in (first, second)] == ['running', 'running']
        assert (await post(f'/jobs/{first}/cancel'))['state'] == 'cancelled'
        assert jobs.get(second)['state'] == 'running'
        release['other'].set()
        await asyncio.wait_for(jobs.wait(second), WAIT)
        assert jobs.get(second)['state'] == 'completed'
        assert jobs.get(first)['state'] == 'cancelled'
        assert all(turn.user not in ('interrupted', 'foreground stop') for turn in controller.memory.turns)

