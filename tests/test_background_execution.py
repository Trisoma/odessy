import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from time import perf_counter

import pytest

from odessy import cli
from odessy.application.bootstrap import create_controller
from odessy.collaboration.config import CollaborationConfig, CollaborationSettings, ParticipantProfile
from odessy.collaboration.jobs import JobManager
from odessy.runtime.types import ConversationContext, ConversationTurn, FinalResponse, ToolRequest


def participant(name, path):
    return ParticipantProfile(name, 'codex', capabilities=('delegate',), workspace=str(path),
                              credential_env='TEST_JOB_KEY')


async def bounded(awaitable):
    return await asyncio.wait_for(awaitable, 5)


@pytest.mark.anyio
@pytest.mark.parametrize('trial', range(10))
async def test_custom_background_dispatch_approval_origin_and_followup(monkeypatch, tmp_path, trial):
    approval = asyncio.Queue()
    entered, release = asyncio.Event(), asyncio.Event()
    observations, observation_times, commands = [], [], []
    prompts = {
        'deny': ToolRequest('agent.delegate', {'participant': 'reader', 'task': 'denied task', 'background': True}),
        'start': ToolRequest('agent.delegate', {'participant': 'reader', 'task': 'inspect build', 'background': True}),
    }

    class Model:
        def propose(self, text, context=None):
            return prompts.get(text, FinalResponse('Second foreground answer'))

        def respond_to_observation(self, text, observation):
            observations.append(observation)
            observation_times.append(perf_counter())
            return FinalResponse('Foreground finished')

    @asynccontextmanager
    async def no_external_tools(*args, **kwargs):
        yield ()

    config = CollaborationConfig(CollaborationSettings(enabled=True), {'reader': participant('reader', tmp_path)})
    monkeypatch.setattr(cli, '_tool_servers', no_external_tools)
    monkeypatch.setattr('odessy.application.bootstrap.load_config', lambda: config)
    monkeypatch.setenv('TEST_JOB_KEY', 'worker-credential-value')
    controller = await create_controller(workspace=tmp_path, model=Model(), durable=False, runtime_selection='legacy')
    controller._conversation_id = 'origin-chat'
    emit = controller.emit
    job_events = []

    def capture(kind, data=None):
        if kind == 'approval_required':
            approval.put_nowait(data)
        if kind == 'job':
            job_events.append(data)
        emit(kind, data)

    async def runner(command, *, on_output, **kwargs):
        commands.append(command)
        on_output('Inspected the build log\n')
        entered.set()
        await release.wait()
        return {'output': 'test_orchid_47 failed'}

    controller.emit = capture
    controller.interactions.emit = capture
    controller.jobs.runner = runner

    async def request(text, allowed, *, revoke=False, **kwargs):
        async def turn():
            return await controller.run_turn(text, **kwargs)

        task = asyncio.create_task(turn())
        try:
            ticket = asyncio.create_task(approval.get())
            try:
                done, _ = await bounded(asyncio.wait((ticket, task), return_when=asyncio.FIRST_COMPLETED))
                if task in done:
                    pytest.fail(f'Turn settled before approval: {task.result()}')
                entry = ticket.result()
            finally:
                ticket.cancel()
                await asyncio.gather(ticket, return_exceptions=True)
            assert entry['operation'] == 'agent.delegate'
            if revoke:
                controller.jobs.profiles['reader'] = replace(config.participants['reader'], command=('changed',))
            controller.answer_approval(entry['id'], allowed)
            now = perf_counter()
            result = await bounded(task)
            return result, observation_times[-1] - now, perf_counter() - now
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        with pytest.raises(PermissionError, match='not approved'):
            await request('deny', False, turn_id='denied-turn')
        original = config.participants['reader']
        try:
            with pytest.raises(PermissionError, match='changed'):
                await request('deny', True, revoke=True, turn_id='revoked-turn')
        finally:
            controller.jobs.profiles['reader'] = original
        assert commands == job_events == []
        assert not controller.jobs.list_summaries()['jobs']
        history = ConversationContext((
            ConversationTurn('reference: worker-credential-value', 'X' * 10000),
            ConversationTurn('PRIVATE_DOC_EXCERPT', ''),
        ))
        ack, ack_seconds, elapsed = await request('start', True, context=history, turn_id='dispatch-turn')
        assert ack.final_text == 'Foreground finished'
        await bounded(entered.wait())
        queued = job_events[0]
        job_id = queued['job_id']
        assert queued['origin'] == {'session_id': controller.id, 'conversation_id': 'origin-chat',
                                    'turn_id': 'dispatch-turn'}
        assert queued['revision'] == 1 and queued['state'] == 'queued'
        assert queued['type'] == 'collaboration.job' and queued['background'] is True
        assert observations[-1].result == {field: queued[field] for field in
                                           ('job_id', 'state', 'origin', 'revision', 'background')}
        command = ' '.join(commands[0])
        assert 'reference:' in command and len(command) < 4096
        assert 'worker-credential-value' not in command and 'PRIVATE_DOC_EXCERPT' not in command
        assert 'reference:' not in str(queued)

        started = perf_counter()
        second = await bounded(controller.run_turn('exit code question'))
        print(f'approval-to-tool-ack={ack_seconds:.4f}s first-turn={elapsed:.4f}s '
              f'second-turn={perf_counter() - started:.4f}s')
        assert second.final_text == 'Second foreground answer'
        assert not release.is_set() and controller.jobs.get(job_id)['state'] == 'running'
        prompts['status'] = ToolRequest('agent.job_status', {'job_id': job_id})
        await bounded(controller.run_turn('status'))
        assert observations[-1].result['state'] == 'running'
        assert not {'task', 'log', 'binding'} & observations[-1].result.keys()
        controller._conversation_id = 'unrelated-chat'
        await bounded(controller.run_turn('status'))
        assert 'Inspected the build log' not in str(observations[-1])
        prompts['cancel'] = ToolRequest('agent.cancel', {'job_id': job_id})
        await bounded(controller.run_turn('cancel'))
        assert controller.jobs.get(job_id)['state'] == 'running'
        release.set()
        await bounded(controller.jobs.wait(job_id))
        assert [event['state'] for event in job_events] == ['queued', 'running', 'running', 'completed']
        assert [event['revision'] for event in job_events] == [1, 2, 3, 4]
        assert all(event['origin'] == queued['origin'] for event in job_events)
        assert job_events[-1]['result'] == 'test_orchid_47 failed' and len(commands) == 1
    finally:
        release.set()
        await controller.close()


@pytest.mark.anyio
@pytest.mark.parametrize('trial', range(10))
async def test_independent_jobs_targeted_cancel_contention_and_cleanup(tmp_path, trial):
    path_a, path_b = (tmp_path / name for name in ('a', 'b'))
    path_a.mkdir()
    path_b.mkdir()
    started = {path: asyncio.Event() for path in (path_a, path_b)}
    released = {path: asyncio.Event() for path in (path_a, path_b)}
    cancelled = asyncio.Event()
    events, started_paths = [], []

    async def runner(command, *, cwd, on_output, **kwargs):
        started_paths.append(cwd)
        started[cwd].set()
        try:
            await released[cwd].wait()
        except asyncio.CancelledError:
            cancelled.set()
            on_output('late output suppressed')
            return {'output': 'late success suppressed'}
        return {'output': 'B finished'}

    jobs = JobManager({name: participant(name, path) for name, path in [('a', path_a), ('b', path_b)]},
                      runner=runner, event_sink=events.append)
    origin = dict(session_id='s', conversation_id='c', turn_id='t')
    kwargs = dict(approved=True, background=True, origin=origin)
    try:
        with pytest.raises(PermissionError, match='approval'):
            await jobs.submit('a', 'task', background=True, origin=origin)
        assert events == started_paths == []
        one, two = await bounded(asyncio.gather(jobs.submit('a', 'task', **kwargs),
                                                jobs.submit('b', 'task', **kwargs)))
        await bounded(asyncio.gather(*(event.wait() for event in started.values())))
        with pytest.raises(ValueError, match='active job'):
            await jobs.submit('a', 'different task', **kwargs)
        with pytest.raises(ValueError, match='already accepted'):
            await jobs.submit('a', 'task', **kwargs)
        with pytest.raises(KeyError):
            jobs.assert_tool_scope(one['job_id'], {**origin, 'session_id': 'other'})
        with pytest.raises(KeyError):
            jobs.assert_tool_scope(one['job_id'], {**origin, 'conversation_id': 'other'})
        jobs.assert_tool_scope(one['job_id'], {**origin, 'turn_id': 'later'})
        first, repeated = await bounded(asyncio.gather(jobs.cancel(one['job_id']), jobs.cancel(one['job_id'])))
        assert cancelled.is_set() and first == repeated and first['state'] == 'cancelled'
        assert first['result'] is None and not first['progress']
        assert jobs.get(two['job_id'])['state'] == 'running'
        released[path_b].set()
        await bounded(jobs.wait(two['job_id']))
        assert jobs.get(two['job_id'])['result'] == 'B finished'
        assert [x['state'] for x in events if x['job_id'] == one['job_id']] == [
            'queued', 'running', 'cancelling', 'cancelled']
        with pytest.raises(ValueError, match='already accepted'):
            await jobs.submit('a', 'task', **kwargs)
        assert len(started_paths) == 2
        started[path_a].clear()
        shutdown = await jobs.submit('a', 'shutdown task', **kwargs)
        await bounded(started[path_a].wait())
        await bounded(jobs.close())
        assert jobs.get(shutdown['job_id'])['state'] == 'cancelled'
        assert not jobs.has_active_work and not jobs._active
    finally:
        for event in released.values():
            event.set()
        await bounded(jobs.close())

@pytest.mark.anyio
async def test_remote_progress_and_cancel_use_acknowledged_id(tmp_path):
    status_entered, release_status, cancel_entered, release_cancel = (asyncio.Event() for _ in range(4))
    calls = []
    events = []

    async def remote(action, args):
        calls.append((action, args.get('job_id')))
        if action == 'start':
            return {'job_id': 'remote-id', 'state': 'running', 'progress': ['checked log']}
        assert args['job_id'] == 'remote-id'
        if action == 'status':
            status_entered.set()
            await release_status.wait()
            return {'state': 'completed', 'result': 'late completion'}
        assert action == 'cancel'
        cancel_entered.set()
        await release_cancel.wait()
        return {'state': 'cancelled'}

    reader = replace(participant('reader', tmp_path), host='remote', workspace='/project')
    jobs = JobManager({'reader': reader}, remote_targets={'remote': remote}, event_sink=events.append)
    origin = dict(session_id='s', conversation_id='c', turn_id='t')
    try:
        job = await jobs.submit('reader', 'check', approved=True, background=True, origin=origin)
        job_id = job['job_id']
        await bounded(status_entered.wait())
        assert (await jobs.refresh(job_id))['progress'] == ['checked log']
        requested = asyncio.create_task(jobs.cancel(job_id))
        await bounded(cancel_entered.wait())
        release_status.set()
        await bounded(jobs.wait(job_id))
        assert jobs.get(job_id)['state'] == 'cancelling'
        release_cancel.set()
        outcome = await bounded(requested)
        assert outcome['state'] == 'cancelled' and outcome['result'] is None
        assert not outcome['remote_state_unknown'] and not jobs.has_active_work
        assert calls == [('start', None), ('status', 'remote-id'), ('cancel', 'remote-id')]
        assert [event['state'] for event in events] == ['queued', 'running', 'running', 'cancelling', 'cancelled']
    finally:
        release_status.set()
        release_cancel.set()
        await bounded(jobs.close())


@pytest.mark.anyio
@pytest.mark.parametrize('background', [False, True])
async def test_remote_cancel_before_ack_never_guesses_remote_job_id(tmp_path, background):
    start_entered = asyncio.Event()
    calls = []

    async def remote(action, args):
        calls.append(action)
        if action != 'start':
            return {'state': 'running'}
        start_entered.set()
        await asyncio.Event().wait()

    reader = replace(participant('reader', tmp_path), host='remote', workspace=f'/project-{background}')
    jobs = JobManager({'reader': reader}, remote_targets={'remote': remote})
    origin = dict(session_id='s', conversation_id='c', turn_id='t')
    try:
        job = await jobs.submit('reader', 'check', approved=True, background=background, origin=origin)
        await bounded(start_entered.wait())
        outcome = await bounded(jobs.cancel(job['job_id']))
        assert outcome['state'] == 'needs_attention' and outcome['remote_state_unknown']
        assert 'remote job ID was not acknowledged' in outcome['error']
        with pytest.raises(ValueError, match='active job'):
            await jobs.submit('reader', 'different task', approved=True, background=background, origin=origin)
        assert calls == ['start']
    finally:
        await bounded(jobs.close())

@pytest.mark.anyio
async def test_desktop_custom_records_background_origin_and_rejects_other_session(monkeypatch, tmp_path):
    httpx = pytest.importorskip('httpx')
    from odessy.application.api import create_app

    monkeypatch.setenv('ODESSY_DEPLOYMENT', 'single')

    approval_required, acknowledged, release, settled = (asyncio.Event() for _ in range(4))
    controllers, faults = [], []

    class Model:
        def propose(self, text, context=None):
            return ToolRequest('agent.delegate', {'participant': 'reader', 'task': 'check', 'background': True})

        def respond_to_observation(self, text, observation):
            assert observation.result['state'] == 'queued'
            acknowledged.set()
            return FinalResponse('Checking in the background')

    @asynccontextmanager
    async def no_external_tools(*args, **kwargs):
        yield ()

    async def runner(*args, **kwargs):
        await release.wait()
        return {'output': '{"type":"item.completed","item":{"type":"agent_message","text":"The fixture failed."}}'}

    async def factory(runtime_selection=None):
        controller = await create_controller(workspace=tmp_path, model=Model(),
                                             durable=False, runtime_selection=runtime_selection)
        controller.jobs.runner = runner
        controllers.append(controller)
        emit = controller.interactions.emit

        def watch(kind, data):
            emit(kind, data)
            if kind == 'approval_required':
                approval_required.set()

        controller.interactions.emit = watch
        run_turn = controller.run_turn

        async def watch_turn(*args, **kwargs):
            try:
                return await run_turn(*args, **kwargs)
            except Exception as exc:
                faults.append(exc)
                raise
            finally:
                settled.set()

        controller.run_turn = watch_turn
        return controller

    config = CollaborationConfig(CollaborationSettings(enabled=True), {'reader': participant('reader', tmp_path)})
    monkeypatch.setattr(cli, '_tool_servers', no_external_tools)
    monkeypatch.setattr('odessy.application.bootstrap.load_config', lambda: config)
    app = create_app(factory, token='test-token', config_path=tmp_path / 'preview.env', conversations_enabled=True)
    monkeypatch.setattr(app.state.basics_composition.checkpoints, 'auto_snapshot', lambda *_: None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                                 headers={'Authorization': 'Bearer test-token'}) as client:
        try:
            created = await client.post('/v1/sessions', json={'runtime': 'legacy'})
            assert created.status_code == 201, created.text
            session = created.json()
            route = f'/v1/sessions/{session["id"]}'
            response = await client.post(f'{route}/turns', json={'text': 'Check in the background'})
            assert response.status_code == 202, response.text
            waiters = [asyncio.create_task(event.wait()) for event in (approval_required, settled)]
            try:
                done, _ = await asyncio.wait(waiters, timeout=20, return_when=asyncio.FIRST_COMPLETED)
                assert done, [(event['type'], event['data'].get('name')) for event in controllers[0].events]
                if faults:
                    raise faults[0]
                assert approval_required.is_set(), controllers[0].events
            finally:
                for waiter in waiters:
                    waiter.cancel()
                await asyncio.gather(*waiters, return_exceptions=True)
            entry = controllers[0].pending_approvals[0]
            accepted = await client.post(f'{route}/approvals/{entry["id"]}', json={'approved': True})
            assert accepted.status_code == 200, accepted.text
            await bounded(acknowledged.wait())
            queued = next(e['data'] for e in controllers[0].events if e['type'] == 'job')
            transcript = next(e['data'] for e in controllers[0].events if e['type'] == 'transcript')
            assert queued['origin'] == {'session_id': session['id'], 'conversation_id': session['conversation_id'],
                                        'turn_id': transcript['turn_id']}
            job_id = queued['job_id']
            other = (await client.post('/v1/sessions', json={'runtime': 'legacy'})).json()
            other_url = f'/v1/sessions/{other["id"]}/jobs/{job_id}'
            assert (await client.get(other_url)).status_code == 404
            assert (await client.post(other_url + '/cancel')).status_code == 404
            assert not release.is_set()
            release.set()
            await bounded(controllers[0].jobs.wait(job_id))
            result = (await client.get(f'{route}/jobs/{job_id}')).json()
            assert result['state'] == 'completed' and result['result'] == 'The fixture failed.'
        finally:
            release.set()
            for controller in controllers:
                closed = await client.delete(f'/v1/sessions/{controller.id}')
                assert closed.status_code == 204
            app.state.conversations.store.close()

@pytest.mark.anyio
@pytest.mark.parametrize('route', ['local', 'remote', 'refresh', 'cancel'])
@pytest.mark.parametrize(('output', 'expected'), [
    ('First finding.\n\nSecond finding.', 'First finding.\n\nSecond finding.'),
    (json.dumps({'type': 'result', 'result': 'First finding.\nSecond finding.'}), 'First finding.\nSecond finding.'),
    ('{"type":"item.started","item":{"type":"agent_message","text":"draft"}}\n' +
     json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'First finding.\nSecond finding.'}}),
     'First finding.\nSecond finding.'),
    ('{"type":"turn.completed","usage":{"input_tokens":10}}', ''),
    ('{"type":"item.started","item":{"type":"agent_message","text":"draft"}}', ''),
    (json.dumps({'type': 'result', 'result': 'worker"credential\nSecond finding.'}), '[REDACTED]\nSecond finding.'),
    ('{"summary":"a JSON answer"}\nSecond finding.', '{"summary":"a JSON answer"}\nSecond finding.'),
])
async def test_background_answer_contract(tmp_path, monkeypatch, route, output, expected):
    monkeypatch.setenv('TEST_JOB_KEY', 'worker"credential')

    async def remote(action, payload):
        if action == 'start' and route in ('refresh', 'cancel'):
            return {'job_id': 'worker', 'state': 'running'}
        if action == 'status' and route in ('refresh', 'cancel'):
            raise ConnectionError('connection interrupted')
        return {'job_id': 'worker', 'state': 'completed', 'result': output}

    async def runner(*args, **kwargs):
        return {'output': output}

    reader = participant('reader', tmp_path)
    if route != 'local':
        reader = replace(reader, host='remote', workspace=f'/answer-{tmp_path.name}')
    jobs = JobManager({'reader': reader}, runner=runner, remote_targets={'remote': remote})
    try:
        job = await jobs.submit('reader', 'check', approved=True, background=True,
                                origin=dict(session_id='s', conversation_id='c', turn_id='t'))
        job_id = job['job_id']
        await bounded(jobs.wait(job_id))
        if route == 'refresh':
            route = 'completed'
            await bounded(jobs.refresh(job_id))
        elif route == 'cancel':
            await bounded(jobs.cancel(job_id))
        result = jobs.get(job_id)
        assert result['state'] == 'completed'
        assert result['result'] == expected
        assert not result['remote_state_unknown']
    finally:
        await bounded(jobs.close())