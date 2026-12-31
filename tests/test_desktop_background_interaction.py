"""Desktop acceptance through authenticated routes and the production Custom tools.

Only provider replies, the worker process and audio I/O are scripted. Job admission,
execution state, event delivery, and conversation storage are the desktop service's.
"""
import asyncio
from collections import deque
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
import json
import threading
from time import perf_counter

import httpx
import pytest

from odessy.application.desktop_voice import DesktopVoice
from odessy.application.serve import create_desktop_app
from odessy.collaboration.config import save_config
from odessy.collaboration.jobs import JobManager
from odessy.models.cloud_model import CloudModel, system_prompt
from odessy.models.ollama_model import _observation_messages, _system_prompt


WAIT = 8
REQUEST = 'Check the latest build log in the background and tell me why it failed.'
ASIDE = 'What does exit code 1 usually mean?'
ASIDE_ANSWER = 'It usually means the command failed.'
SPOKEN = 'Explain what a build artifact is.'
SPOKEN_ANSWER = 'A build artifact is a file produced by the build.'
FAILING_TEST = 'test_widget_timeout'


class Provider:
    def __init__(self):
        self.steps = deque()
        self.calls = 0
        self.work_ms = 0.0
        self.model = CloudModel('openai', 'fixture-model', 'fixture-key', retries=0)
        self.model._post_chat = self.reply

    def expect(self, user, *, text='', tool=None, arguments=None, check=None):
        self.steps.append((user, text, tool, arguments, check))

    def reply(self, payload, _speech=None):
        started = perf_counter()
        self.calls += 1
        user, text, tool, arguments, check = self.steps.popleft()
        assert payload['model'] == 'fixture-model'
        messages = payload['messages']
        assert [item['content'] for item in messages if item['role'] == 'user'][-1] == user
        if check:
            check(messages)
        message = {'role': 'assistant', 'content': text}
        if tool:
            offered = {item['function']['name']: item['function']['parameters']
                       for item in payload['tools']}
            assert tool in offered, f'{tool} not in the configured model tool roster'
            assert set(arguments) <= set(offered[tool]['properties']), (
                f'{tool} does not advertise {set(arguments) - set(offered[tool]["properties"])}')
            message['tool_calls'] = [{
                'id': f'call_{self.calls}', 'type': 'function',
                'function': {'name': tool, 'arguments': json.dumps(arguments)},
            }]
        self.work_ms += (perf_counter() - started) * 1000
        return {'choices': [{'message': message, 'finish_reason': 'tool_calls' if tool else 'stop'}]}


@dataclass
class Worker:
    started: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)
    exited: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    started_at: float = 0
    released_at: float = 0
    late_completion: bool = False

    async def run(self, workspace, on_output):
        self.started_at = perf_counter()
        on_output('Read the build log.\n')
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            if not self.late_completion:
                raise
        finally:
            self.exited.set()
        self.released_at = perf_counter()
        failure = (workspace / 'build.log').read_text(encoding='utf8').strip()
        answer = f'The build failed: {failure}.\nSee the build report for details.'
        output = '\n'.join(map(json.dumps, (
            {'type': 'item.completed', 'item': {'type': 'command_execution', 'output': 'RAW TOOL LOG'}},
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': answer}},
        )))
        return {'state': 'completed', 'output': output}


class Audio:
    def __init__(self):
        self.text = ''
        self.spoken = []
        self.speaking = asyncio.Event()
        self.release = asyncio.Event()
        self.announced = asyncio.Event()
        self.wake = None

    async def start(self):
        pass

    async def finish(self):
        return self.text

    async def speak(self, text):
        self.spoken.append(text)
        if text == SPOKEN_ANSWER:
            self.speaking.set()
            await self.release.wait()
        if FAILING_TEST in text:
            self.announced.set()

    async def cancel(self):
        self.release.set()

    async def close(self):
        await self.cancel()

    def make_wake(self, **callbacks):
        self.wake = WakeAudio(callbacks)
        return self.wake


class WakeAudio:
    def __init__(self, callbacks):
        self.submit = callbacks['submit_voice']

    async def start(self):
        return True

    async def set_typed_turn(self, active):
        pass

    async def aclose(self, *, preserve_turn):
        pass


class Desktop:
    def __init__(self, app, client):
        self.app, self.client = app, client

    async def request(self, path, *, method='GET', body=None, status=200):
        response = await self.client.request(method, path, json=body)
        assert response.status_code == status, response.text
        return response.json() if status != 204 else None

    async def new(self):
        return await self.request('/v1/sessions', method='POST', body={'runtime': 'custom'}, status=201)

    async def turn(self, sid, text):
        return await self.request(f'/v1/sessions/{sid}/turns', method='POST', body={'text': text}, status=202)

    async def voice(self, sid, action, **values):
        return await self.request(f'/v1/sessions/{sid}/voice', method='POST', body={'action': action, **values})

    async def announce(self, sid, job_id):
        result = await self.request(f'/v1/sessions/{sid}/voice/background-result',
                                    method='POST', body={'job_id': job_id})
        return result['status']

    async def say(self, sid, audio, text):
        audio.text = text
        capture = await self.voice(sid, 'start_capture')
        await self.voice(sid, 'finish_capture', capture_id=capture['capture_id'])

    async def approval(self, sid, approved, *, after=0):
        event = await self.event(sid, 'approval_required', after=after)
        assert event['data']['operation'] == 'agent.delegate'
        await self.event(sid, 'interaction_ready', after=event['id'],
                         predicate=lambda data: data['id'] == event['data']['id'])
        await self.request(f'/v1/sessions/{sid}/approvals/{event["data"]["id"]}',
                           method='POST', body={'approved': approved})
        return event

    async def event(self, sid, kind, *, after=0, predicate=lambda data: True):
        # Use the real replay/live stream source; in-process ASGITransport buffers SSE.
        controller = self.app.state.sessions[sid]
        async def matching():
            async with aclosing(controller.subscribe(after)) as events:
                async for event in events:
                    if event['type'] == kind and predicate(event['data']):
                        return event
                    if event['type'] == 'error':
                        pytest.fail(f'Desktop turn failed: {event["data"]}')
        try:
            return await asyncio.wait_for(matching(), WAIT)
        except asyncio.TimeoutError:
            pytest.fail(f'No {kind!r} event; observed: '
                        f'{[(e["type"], e["data"].get("state")) for e in controller.events if e["id"] > after]}')

    async def finish_turn(self, sid):
        task = self.app.state.turn_tasks.get(sid)
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), WAIT)

    async def answer(self, sid, *, after):
        event = await self.event(sid, 'result', after=after)
        await self.finish_turn(sid)
        return event

    async def results(self, cid, job_id):
        page = await self.request(f'/v1/conversations/{cid}/messages')
        return [item['payload'] for item in page['messages'] if item['kind'] == 'background_result'
                and item['payload']['job_id'] == job_id]


@pytest.fixture
def desktop_fixture(tmp_path, monkeypatch):
    workspaces = {name: tmp_path / name for name in ('reader', 'other')}
    for name, path in workspaces.items():
        path.mkdir()
        failure = FAILING_TEST if name == 'reader' else 'test_other_timeout'
        (path / 'build.log').write_text(f'{failure} exceeded its deadline\n', encoding='utf8')
    monkeypatch.setenv('ODESSY_SESSION_STATE_DIR', str(tmp_path / 'sessions'))
    monkeypatch.setenv('ODESSY_NODE_TOOLS_DIR', str(tmp_path / 'missing-node-tools'))
    monkeypatch.setenv('ODESSY_DEPLOYMENT', 'single')
    monkeypatch.setenv('ODESSY_MONITORING', 'off')
    monkeypatch.setenv('ODESSY_SSH_COMPUTER', 'off')
    config = {'settings': {'enabled': True}, 'participants': {
        name: {'adapter': 'custom_agent', 'workspace': str(path), 'capabilities': ['delegate'],
               'command': ['fixture-worker', name], 'allowed_modes': ['advice']}
        for name, path in workspaces.items()
    }}
    provider, audio = Provider(), Audio()
    workers = {name: Worker() for name in workspaces}
    dispatches = []

    async def runner(_manager, command, *, cwd, env, on_output):
        executable, name = command
        assert executable == 'fixture-worker' and cwd == workspaces[name]
        dispatches.append(name)
        return await workers[name].run(cwd, on_output)

    monkeypatch.setattr(JobManager, '_subprocess', runner)

    @asynccontextmanager
    async def service(*, enabled=True, can_delegate=True):
        participants = config['participants'] if can_delegate else {
            name: {**profile, 'capabilities': ['consult']} for name, profile in config['participants'].items()
        }
        save_config({'settings': {'enabled': enabled}, 'participants': participants})
        app = create_desktop_app(workspace=tmp_path, model=provider.model, backend='openai',
                                 desktop_voice=DesktopVoice(lambda: audio, host='fixture'),
                                 token='fixture-token')
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url='http://desktop',
                headers={'Authorization': 'Bearer fixture-token'}) as client:
            yield Desktop(app, client)

    return service, provider, audio, workers, dispatches


def expect_status(messages, value):
    assert any(item['role'] == 'tool' and value in str(item['content']) for item in messages), messages


def test_custom_prompt_without_admitted_collaboration_does_not_offer_background_tools():
    for prompt in (system_prompt(), _system_prompt(), _observation_messages('Question', [])[0]['content']):
        assert 'Do not silently run it in the foreground' in prompt
        assert 'background=true' not in prompt


@pytest.mark.anyio
@pytest.mark.parametrize('enabled', [False, True], ids=['disabled-collaboration', 'no-eligible-delegate'])
async def test_unavailable_background_work_is_honest_and_never_dispatches(desktop_fixture, enabled):
    service, model, _audio, _workers, dispatches = desktop_fixture

    def check_no_background_tool(messages):
        prompt = messages[0]['content']
        assert 'Do not silently run it in the foreground' in prompt
        assert 'background=true' not in prompt

    answer = 'Background investigations are unavailable in this chat.'
    model.expect(REQUEST, text=answer, check=check_no_background_tool)
    async with service(enabled=enabled, can_delegate=not enabled) as desktop:
        sid = (await desktop.new())['id']
        await desktop.turn(sid, REQUEST)
        response = await desktop.answer(sid, after=0)
        assert response['data']['final_text'] == answer
        assert dispatches == [] and model.calls == 1 and not model.steps
        assert not any(event['type'] in {'job', 'approval_required'}
                       for event in desktop.app.state.sessions[sid].events)


def script_job(provider, text, name, *, approved=True):
    def prompt_has_contract(messages):
        system = messages[0]['content']
        assert 'agent__delegate' in system and 'background=true' in system
        assert 'Do not poll, wait, or resubmit it' in system

    provider.expect(text, tool='agent__delegate', check=prompt_has_contract, arguments={
        'participant': name, 'task': 'Read the latest build log and explain the failure.',
        'mode': 'advice', 'background': True,
    })
    if approved:
        provider.expect(text, text='I started the investigation.',
                        check=lambda messages: expect_status(messages, 'job_id'))


@pytest.mark.anyio
@pytest.mark.parametrize('aside_mode', ('typed', 'speech'))
async def test_conversation_overlaps_job_and_reports_saved_finding(
        desktop_fixture, record_property, aside_mode):
    service, model, audio, workers, dispatches = desktop_fixture
    worker = workers['reader']
    async with service() as desktop:
        session = await desktop.new()
        sid, cid = session['id'], session['conversation_id']
        script_job(model, REQUEST, 'reader')
        await desktop.turn(sid, REQUEST)
        approved = await desktop.approval(sid, True)
        await asyncio.wait_for(worker.started.wait(), WAIT)
        running = await desktop.event(sid, 'job', predicate=lambda data: data.get('state') == 'running')
        job_id = running['data']['job_id']
        ack = await desktop.answer(sid, after=approved['id'])
        assert not worker.exited.is_set()
        assert 'started the investigation' in ack['data']['final_text']
        assert dispatches == ['reader']
        other = await desktop.new()
        assert await desktop.results(other['conversation_id'], job_id) == []
        await desktop.request(f'/v1/sessions/{other["id"]}/jobs/{job_id}', status=404)

        model.expect(ASIDE, text=ASIDE_ANSWER)
        aside_start, model_before = perf_counter(), model.work_ms
        if aside_mode == 'typed':
            await desktop.turn(sid, ASIDE)
        else:
            await desktop.say(sid, audio, ASIDE)
        aside = await desktop.answer(sid, after=ack['id'])
        aside_end, aside_model_ms = perf_counter(), model.work_ms - model_before
        assert aside['data']['final_text'] == ASIDE_ANSWER and not worker.exited.is_set()
        projected = await desktop.results(cid, job_id)
        assert len(projected) == 1 and projected[0]['state'] == 'running'

        model.expect(SPOKEN, text=SPOKEN_ANSWER)
        await desktop.say(sid, audio, SPOKEN)
        await asyncio.wait_for(audio.speaking.wait(), WAIT)
        assert not worker.exited.is_set()
        worker.release.set()
        complete = await desktop.event(sid, 'job', after=running['id'], predicate=lambda data:
                                       data.get('job_id') == job_id and data.get('state') == 'completed')
        projected = await desktop.results(cid, job_id)
        displayed_at = perf_counter()
        assert worker.started_at < aside_end < worker.released_at
        assert len(projected) == 1 and projected[0]['state'] == 'completed'
        assert projected[0]['text'] == (
            f'The build failed: {FAILING_TEST} exceeded its deadline.\nSee the build report for details.'
        )
        assert await desktop.results(other['conversation_id'], job_id) == []
        # The Dart client schedules this request from live events. The real endpoint
        # must reject even a raced request until the foreground and player are idle.
        assert await desktop.announce(sid, job_id) == 'busy'
        assert not audio.announced.is_set(), 'No job announcement while foreground audio is playing'
        audio.release.set()
        spoken = await desktop.answer(sid, after=aside['id'])
        assert await desktop.announce(sid, job_id) == 'attempted'
        assert audio.announced.is_set()
        assert await desktop.announce(sid, job_id) == 'skipped'
        assert await desktop.announce(other['id'], job_id) == 'skipped'

        followup = 'Which test failed?'
        def from_history(messages):
            assert FAILING_TEST in json.dumps(messages[:-1])
        model.expect(followup, text=f'{FAILING_TEST} failed.', check=from_history)
        await desktop.turn(sid, followup)
        followup_result = await desktop.answer(sid, after=max(complete['id'], spoken['id']))
        assert followup_result['data']['final_text'] == f'{FAILING_TEST} failed.'
        assert dispatches == ['reader'] and not model.steps
        assert sum(FAILING_TEST in text for text in audio.spoken) == 1
        queued = await desktop.event(sid, 'job', predicate=lambda data:
                                     data['job_id'] == job_id and data['state'] == 'queued')
        record_property('dispatch_to_ack_ms', (ack['time'] - queued['time']) * 1000)
        record_property('second_turn_ms', (aside_end - aside_start) * 1000)
        record_property('second_turn_scripted_provider_ms', aside_model_ms)
        record_property('result_to_projection_read_ms', (displayed_at - worker.released_at) * 1000)

    calls, spoken = model.calls, list(audio.spoken)
    async with service() as restored:
        meta = await restored.request(f'/v1/conversations/{cid}')
        resumed = await restored.request(f'/v1/conversations/{cid}/resume', method='POST',
                                         body={'expected_revision': meta['revision']})
        assert resumed['conversation_id'] == cid
        assert await restored.results(cid, job_id) == projected
        assert await restored.announce(resumed['session_id'], job_id) == 'skipped'
        assert dispatches == ['reader'] and model.calls == calls and audio.spoken == spoken
        after_reopen = 'Remind me which build test timed out.'
        model.expect(after_reopen, text=f'{FAILING_TEST} timed out.', check=from_history)
        reopened_sid = resumed['session_id']
        cursor = max((e['id'] for e in restored.app.state.sessions[reopened_sid].events), default=0)
        await restored.turn(reopened_sid, after_reopen)
        answer = await restored.answer(reopened_sid, after=cursor)
        assert answer['data']['final_text'] == f'{FAILING_TEST} timed out.'
        assert dispatches == ['reader'] and model.calls == calls + 1 and not model.steps


@pytest.mark.anyio
async def test_job_completion_stays_in_original_chat_while_another_chat_speaks(desktop_fixture):
    service, model, audio, workers, dispatches = desktop_fixture
    worker = workers['reader']
    async with service() as desktop:
        origin = await desktop.new()
        script_job(model, REQUEST, 'reader')
        await desktop.turn(origin['id'], REQUEST)
        approved = await desktop.approval(origin['id'], True)
        await asyncio.wait_for(worker.started.wait(), WAIT)
        running = await desktop.event(origin['id'], 'job', predicate=lambda data: data['state'] == 'running')
        job_id = running['data']['job_id']
        await desktop.answer(origin['id'], after=approved['id'])

        other = await desktop.new()
        other_sid = other['id']

        def no_origin_context(messages):
            payload = json.dumps(messages)
            assert all(value not in payload for value in (REQUEST, job_id, FAILING_TEST))

        model.expect(SPOKEN, text=SPOKEN_ANSWER, check=no_origin_context)
        await desktop.say(other_sid, audio, SPOKEN)
        await asyncio.wait_for(audio.speaking.wait(), WAIT)
        assert not worker.exited.is_set()
        worker.release.set()
        await desktop.event(origin['id'], 'job', after=running['id'],
                            predicate=lambda data: data['job_id'] == job_id and data['state'] == 'completed')
        saved, = await desktop.results(origin['conversation_id'], job_id)
        assert saved['state'] == 'completed' and FAILING_TEST in saved['text']
        assert await desktop.results(other['conversation_id'], job_id) == []
        assert not audio.announced.is_set()

        audio.release.set()
        finished = await desktop.answer(other_sid, after=0)
        assert finished['data']['final_text'] == SPOKEN_ANSWER
        assert await desktop.announce(other_sid, job_id) == 'skipped'
        question, answer = 'Which test failed?', 'This chat does not have a build result.'
        model.expect(question, text=answer, check=no_origin_context)
        await desktop.turn(other_sid, question)
        response = await desktop.answer(other_sid, after=finished['id'])
        assert response['data']['final_text'] == answer
        assert not any(event['type'] == 'job' for event in desktop.app.state.sessions[other_sid].events)
        assert audio.spoken == [SPOKEN_ANSWER]
        assert dispatches == ['reader'] and not model.steps


@pytest.mark.anyio
async def test_denial_and_wake_interruption_then_targeted_cancellation(desktop_fixture, monkeypatch):
    service, model, audio, workers, dispatches = desktop_fixture
    first, second = workers.values()
    first.late_completion = True
    async with service() as desktop:
        sid = (await desktop.new())['id']
        denied = 'Look into the network log separately, but ask me first.'
        script_job(model, denied, 'reader', approved=False)
        await desktop.turn(sid, denied)
        approval = await desktop.approval(sid, False)
        response = await desktop.event(sid, 'error', after=approval['id'])
        await desktop.finish_turn(sid)
        assert response['data']['message'] == 'The action was not approved'
        assert dispatches == [] and not model.steps and model.calls == 1
        assert not any(event['type'] == 'job' for event in desktop.app.state.sessions[sid].events)

        script_job(model, REQUEST, 'reader')
        await desktop.turn(sid, REQUEST)
        approval = await desktop.approval(sid, True, after=response['id'])
        await asyncio.wait_for(first.started.wait(), WAIT)
        first_job = await desktop.event(sid, 'job', after=approval['id'], predicate=lambda data:
                                        data.get('participant') == 'reader' and data.get('state') == 'running')
        settled = await desktop.answer(sid, after=approval['id'])

        await desktop.voice(sid, 'enable_wake')
        interrupted = 'Start explaining how caches work.'
        loop = asyncio.get_running_loop()
        generation_started, generation_release = asyncio.Event(), threading.Event()
        def hold_generation(_messages):
            loop.call_soon_threadsafe(generation_started.set)
            assert generation_release.wait(WAIT), 'Interrupted model fixture was not released'
        model.expect(interrupted, text='Do not finish this answer.', check=hold_generation)
        controller = desktop.app.state.sessions[sid]
        stop_requested = asyncio.Event()
        stop_turn = controller.stop

        async def observe_stop():
            stop_requested.set()
            return await stop_turn()

        monkeypatch.setattr(controller, 'stop', observe_stop)
        stop = asyncio.Event()
        wake_turn = asyncio.create_task(audio.wake.submit(interrupted, stop, None))
        try:
            await asyncio.wait_for(generation_started.wait(), WAIT)
            stop.set()
            # A synchronous provider can only return once its boundary unblocks.
            # Observe the controller's cancellation before releasing it; the
            # terminal event is deliberately emitted after adapter cleanup.
            await asyncio.wait_for(stop_requested.wait(), WAIT)
        finally:
            generation_release.set()
            await asyncio.wait_for(wake_turn, WAIT)
        await desktop.event(sid, 'stopped', after=settled['id'])
        assert not first.cancelled and not first.exited.is_set()
        await desktop.voice(sid, 'disable_wake')

        independent = 'Have the other reader investigate in parallel.'
        script_job(model, independent, 'other')
        await desktop.turn(sid, independent)
        approval = await desktop.approval(sid, True, after=settled['id'])
        await asyncio.wait_for(second.started.wait(), WAIT)
        second_job = await desktop.event(sid, 'job', after=approval['id'], predicate=lambda data:
                                         data.get('participant') == 'other' and data.get('state') == 'running')
        settled = await desktop.answer(sid, after=approval['id'])
        first_id, second_id = first_job['data']['job_id'], second_job['data']['job_id']
        assert first_id != second_id and dispatches == ['reader', 'other']
        assert not first.exited.is_set() and not second.exited.is_set()

        cancel = 'Cancel the first investigation only.'
        def check_job_references(messages):
            # The cancellation request contains no ID. A fresh provider turn must
            # receive both distinct live job references from this conversation.
            context = '\n'.join(str(message['content']) for message in messages[1:-1])
            assert first_id in context and second_id in context, (
                'The model cannot disambiguate the running jobs: their IDs are absent from its context')

        model.expect(cancel, tool='agent__cancel', arguments={'job_id': first_id}, check=check_job_references)
        model.expect(cancel, text='I stopped the first investigation.',
                     check=lambda messages: expect_status(messages, 'cancelled'))
        await desktop.turn(sid, cancel)
        cancelled = await desktop.event(sid, 'job', after=settled['id'], predicate=lambda data:
                                         data.get('job_id') == first_id and data.get('state') == 'cancelled')
        await desktop.answer(sid, after=settled['id'])
        assert first.cancelled and not second.cancelled and not second.exited.is_set()

        second.release.set()
        await desktop.event(sid, 'job', after=cancelled['id'], predicate=lambda data:
                            data.get('job_id') == second_id and data.get('state') == 'completed')
        first_status = await desktop.request(f'/v1/sessions/{sid}/jobs/{first_id}')
        assert first_status['state'] == 'cancelled'
        cid = (await desktop.request(f'/v1/sessions/{sid}'))['conversation_id']
        assert [item['state'] for item in await desktop.results(cid, first_id)] == ['cancelled']
        assert not any(FAILING_TEST in text for text in audio.spoken)
        assert dispatches == ['reader', 'other'] and not model.steps
