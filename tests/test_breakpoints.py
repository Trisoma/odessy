"""Execution breakpoints: sanitized payloads, idempotence, listing, is_critical."""
import asyncio
import json
import sqlite3
from contextlib import closing
import uuid

import pytest

from odessy.application.breakpoints import BreakpointHook, BreakpointService, is_critical
from odessy.application.breakpoints.policy import SIDE_EFFECT_TOOLS
from odessy.application.breakpoints.service import Unsupported
from odessy.application.checkpoints.service import CheckpointError
from odessy.application.conversations.store import Conflict, ConversationStore, Invalid


def make_store(tmp_path):
    return ConversationStore(tmp_path / 'conversations.sqlite3')


def seed(store, title='First'):
    project = store.create_project('Work')
    row = store.create(conversation_id=uuid.uuid4().hex, project_id=project['id'],
                       engine='legacy', profile='default', title=title)
    return row


class FixedClock:
    def __init__(self, value='2026-11-23T08:00:00Z'):
        self.value = value
    def __call__(self):
        return self.value


def test_is_critical_whitelist_risk_and_external():
    for name in SIDE_EFFECT_TOOLS:
        assert is_critical(name, {}, None) is True
    assert is_critical('filesystem.read', {}, None) is False
    assert is_critical('calculator.eval', {}, None) is False
    high = type('Decision', (), {'risk': 'high'})()
    assert is_critical('some_new_builtin', {}, high, external=False) is True
    low = type('Decision', (), {'risk': 'low'})()
    assert is_critical('some_new_builtin', {}, low, external=False) is False
    # Configured external tools are always critical.
    assert is_critical('mcp.custom_action', {}, None) is True
    assert is_critical('filesystem.read', {}, None, external=True) is True
    assert is_critical('', {}, None) is False


def test_record_breakpoint_is_sanitized_and_excluded_from_messages(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    event = service.record(
        conversation['id'], kind='critical-before', session_id='a' * 32,
        user_prompt='please write the file',
        tool={
            'name': 'filesystem.write', 'risk': 'high', 'policy_outcome': 'confirm',
            'status': 'pending',
            'arguments': {'path': 'src/a.py', 'content': 'TOP_SECRET_VALUE_12345',
                          'api_key': 'sk-abcdefghijklmnop', 'password': 123456},
        },
        cursor={'first_event_sequence': 1, 'last_event_sequence': 4},
    )
    payload = store.event_by_id(conversation['id'], event['id'])['payload']
    projection = payload['tool']['arguments_projection']
    # Values are never stored verbatim; only types/lengths/digests/excerpts.
    assert 'TOP_SECRET_VALUE_12345' not in str(payload)
    assert projection['content']['type'] == 'string'
    assert projection['content']['len'] == len('TOP_SECRET_VALUE_12345')
    assert projection['api_key'] == {'type': 'str'}
    assert projection['password'] == {'type': 'int'}
    # Breakpoints never surface as messages.
    assert [m['kind'] for m in store.messages(conversation['id'])['messages']] == []
    # But the timeline path includes them.
    assert store.breakpoints(conversation['id'])[0]['event_id'] == event['id']


def test_breakpoint_ids_are_idempotent_via_store(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    event = service.record(conversation['id'], kind='step', session_id='b' * 32)
    rev = store.get(conversation['id'])['revision']
    original = store.event_by_id(conversation['id'], event['id'])
    # Replaying the same event id cannot duplicate history.
    again = store.append(conversation['id'], event_id=event['id'], kind='breakpoint',
                         payload=original['payload'])
    assert again['event_id'] == original['event_id']
    assert again['sequence'] == original['sequence']
    assert store.get(conversation['id'])['revision'] == rev


def test_hook_before_after_and_task_anchor(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    ctx = {'turn_id': 't1', 'user_prompt': 'do the thing', 'last_sequence': 2,
           'files_sha256': {'src/a.py': 'deadbeef'}}
    hook = BreakpointHook(service, conversation_id=conversation['id'],
                          session_id='c' * 32, get_context=lambda: ctx)
    start = hook.begin_turn('t1', 'do the thing')
    assert start['kind'] == 'task-start'
    assert start['task']['turn_id'] == 't1'
    assert hook._task_start_breakpoint == start['id']
    decision = type('Decision', (), {'risk': 'high', 'action': 'confirm'})()
    before = hook.before_tool(name='filesystem.write', arguments={'path': 'src/a.py'},
                              decision=decision, call_id='call-1')
    assert before['kind'] == 'critical-before'
    assert before['resume']['undo_boundaries'] == [start['id']]
    after = hook.after_tool(name='filesystem.write', arguments={'path': 'src/a.py'},
                            decision=decision, call_id='call-1', status='ok')
    assert after['kind'] == 'critical-after'
    assert after['completed']['ok_tool_calls'] == ['call-1']
    step = hook.step()
    assert step['kind'] == 'step'
    assert hook._task_start_breakpoint == start['id']
    # task-start + critical-before + critical-after + step.
    assert len(store.breakpoints(conversation['id'])) == 4


def test_hook_non_critical_tool_writes_nothing(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    hook = BreakpointHook(service, conversation_id=conversation['id'], session_id='d' * 32)
    assert hook.before_tool(name='filesystem.read', arguments={'path': 'x'}, call_id='r1') is None
    assert store.breakpoints(conversation['id']) == ()


def test_undo_marks_history_without_deleting(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    store.append(conversation['id'], event_id='u1', kind='user', payload={'text': 'q'})
    anchor = service.record(conversation['id'], kind='critical-before', session_id='e' * 32,
                            tool={'name': 'filesystem.write', 'call_id': 'call-1'},
                            cursor={'first_event_sequence': 1, 'last_event_sequence': 2})
    store.append(conversation['id'], event_id='a1', kind='assistant', payload={'text': 'a'})
    revision = store.get(conversation['id'])['revision']
    result = service.undo(conversation['id'], anchor['id'], expected_revision=revision,
                          session_id='e' * 32)
    assert result['undo_of'] == anchor['id']
    assert result['history_preserved'] is True
    # Original events still present; undo is append-only.
    kinds = [e['kind'] for e in store.raw_events(conversation['id'])]
    assert 'user' in kinds and 'assistant' in kinds and 'undo' in kinds


def test_sequence_bounds_is_lightweight_and_correct(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    assert store.sequence_bounds(conversation['id']) == (0, 0)
    store.append(conversation['id'], event_id='u1', kind='user', payload={'text': 'q'})
    store.append(conversation['id'], event_id='a1', kind='assistant', payload={'text': 'a'})
    assert store.sequence_bounds(conversation['id']) == (1, 2)


def test_hook_timer_breakpoint_respects_interval(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    clock = {'now': 0.0}
    hook = BreakpointHook(service, conversation_id=conversation['id'], session_id='9' * 32,
                          timer_seconds=60.0, clock=lambda: clock['now'])
    # First tick before the interval: no write.
    assert hook.tick() is None
    clock['now'] = 61.0
    result = hook.tick()
    assert result is not None and result['kind'] == 'timer'
    # A write resets the clock; immediate tick does nothing.
    assert hook.tick() is None


def test_settle_after_restart_reports_interrupts(tmp_path):
    from odessy.application.conversations.lifecycle import settle_after_restart
    store = make_store(tmp_path)
    conversation = seed(store)
    store.append(conversation['id'], event_id='u1', kind='user', payload={'text': 'q'})
    store.append(conversation['id'], event_id='tc', kind='tool_call',
                 payload={'call_id': 'open-call', 'name': 'filesystem.write'})
    seen = []
    count = settle_after_restart(store, on_interrupt=lambda cid, reason, details: seen.append((cid, reason)))
    assert count >= 1
    assert any(reason == 'restart:tools' for _, reason in seen)


def test_undo_rejects_conflict_and_unknown_anchor(tmp_path):
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    with pytest.raises(Invalid):  # malformed breakpoint id
        service.undo(conversation['id'], 'not-a-bp', expected_revision=0)
    anchor = service.record(conversation['id'], kind='step', session_id='f' * 32)
    with pytest.raises(Conflict):  # revision mismatch
        service.undo(conversation['id'], anchor['id'], expected_revision=0)


class _FakeCheckpoints:
    """Records what revision undo_async passes to restore; review is a no-op."""
    def __init__(self, checkpoint_revision):
        self.checkpoint_revision = checkpoint_revision
        self.restore_revisions = []

    def preview(self, sid, cid):
        return {'preview_hash': 'a' * 64,
                'expected_revision': self.checkpoint_revision,
                'changes': []}

    async def run_async(self, function, *args, **kwargs):
        return function(*args, **kwargs)

    def restore(self, sid, cid, *, preview_hash, expected_revision, commit_restore):
        def apply():
            self.restore_revisions.append(expected_revision)
            return {'safety_checkpoint_id': 'ckpt_' + '0' * 32}
        return commit_restore(apply)


def test_undo_async_passes_checkpoint_revision_not_conversation_revision(tmp_path):
    """Regression: restore validates the checkpoint revision, never the conversation one.

    The two are independent counters. Passing the conversation revision makes
    CheckpointService.restore raise 409 and file rollback never happens.
    """
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    checkpoints = _FakeCheckpoints(checkpoint_revision=3)
    service.checkpoints = checkpoints

    anchor = service.record(
        conversation['id'], kind='critical-before', session_id='e' * 32,
        workspace={'snapshot_ref': 'refs/odessy/checkpoints/ckpt_' + '0' * 32},
        cursor={'first_event_sequence': 1, 'last_event_sequence': 1})
    revision = store.get(conversation['id'])['revision']
    # Make the two counters clearly different so a mix-up cannot pass by accident.
    assert revision != checkpoints.checkpoint_revision

    result = asyncio.run(service.undo_async(
        conversation['id'], anchor['id'], expected_revision=revision, session_id='e' * 32))

    assert checkpoints.restore_revisions == [checkpoints.checkpoint_revision]
    assert result['file_rollback']['status'] == 'restored'


def test_undo_async_reports_expired_snapshot_without_losing_history(tmp_path):
    """A pruned snapshot no longer fails the undo; it reports snapshot_expired."""
    class Expired:
        def preview(self, sid, cid):
            raise CheckpointError(404, 'Checkpoint not found')

        async def run_async(self, function, *args, **kwargs):
            pytest.fail('restore must not be attempted for an expired snapshot')

    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    service.checkpoints = Expired()
    anchor = service.record(
        conversation['id'], kind='critical-before', session_id='e' * 32,
        workspace={'snapshot_ref': 'refs/odessy/checkpoints/ckpt_' + '0' * 32},
        cursor={'first_event_sequence': 1, 'last_event_sequence': 1})
    revision = store.get(conversation['id'])['revision']

    result = asyncio.run(service.undo_async(
        conversation['id'], anchor['id'], expected_revision=revision, session_id='e' * 32))

    assert result['file_rollback']['status'] == 'snapshot_expired'
    assert result['undo_of'] == anchor['id']
    assert result['history_preserved'] is True
    # The undo event was still appended.
    kinds = [e['kind'] for e in store.raw_events(conversation['id'])]
    assert 'undo' in kinds


def test_undo_async_propagates_non_notfound_preview_errors(tmp_path):
    """Only a genuine 404 is tolerated; other preview failures still surface."""
    class Broken:
        def preview(self, sid, cid):
            raise CheckpointError(503, 'preview exploded')

    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    service.checkpoints = Broken()
    anchor = service.record(
        conversation['id'], kind='critical-before', session_id='e' * 32,
        workspace={'snapshot_ref': 'refs/odessy/checkpoints/ckpt_' + '0' * 32})
    revision = store.get(conversation['id'])['revision']
    with pytest.raises(Exception, match='preview exploded'):
        asyncio.run(service.undo_async(
            conversation['id'], anchor['id'], expected_revision=revision, session_id='e' * 32))


def test_undo_async_does_not_mask_session_not_found_as_expired(tmp_path):
    """A bad session_id 404 must propagate, not be reported as snapshot_expired."""
    class BadSession:
        def preview(self, sid, cid):
            raise CheckpointError(404, 'Session not found')

    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    service.checkpoints = BadSession()
    anchor = service.record(
        conversation['id'], kind='critical-before', session_id='e' * 32,
        workspace={'snapshot_ref': 'refs/odessy/checkpoints/ckpt_' + '0' * 32})
    revision = store.get(conversation['id'])['revision']
    with pytest.raises(Exception, match='Session not found'):
        asyncio.run(service.undo_async(
            conversation['id'], anchor['id'], expected_revision=revision, session_id='e' * 32))


def test_undo_then_resume_excludes_undone_task(tmp_path):
    """End-to-end: a real breakpoint undo marks the range that resume must skip."""
    store = make_store(tmp_path)
    conversation = seed(store)
    cid = conversation['id']
    service = BreakpointService(store, clock=FixedClock())
    hook = BreakpointHook(service, conversation_id=cid, session_id='e' * 32)

    # A good turn before the task.
    store.append(cid, event_id='u0', kind='user', payload={'text': 'good question'})
    store.append(cid, event_id='a0', kind='assistant', payload={'text': 'good answer'})
    # Task starts: baseline breakpoint becomes the undo boundary.
    start = hook.begin_turn('t1', 'bad task')
    # Bad task turns.
    store.append(cid, event_id='u1', kind='user', payload={'text': 'do the bad task'})
    store.append(cid, event_id='a1', kind='assistant', payload={'text': 'did the bad task'})

    revision = store.get(cid)['revision']
    result = service.undo(cid, start['id'], expected_revision=revision, session_id='e' * 32)
    assert result['undo_of'] == start['id']

    undo_event = store.event_by_id(cid, result['undo_id'])
    payload = undo_event['payload']
    assert payload['invalidates_from_sequence'] == start['sequence']

    prepared = store.prepare_resume(cid)
    assert prepared['turns'] == [{'user': 'good question', 'assistant': 'good answer'}]


def test_undo_same_anchor_twice_is_refused(tmp_path):
    """A second undo of the same breakpoint is a conflict, not a duplicate event."""
    store = make_store(tmp_path)
    conversation = seed(store)
    service = BreakpointService(store, clock=FixedClock())
    anchor = service.record(conversation['id'], kind='task-start', session_id='e' * 32)
    first = service.undo(conversation['id'], anchor['id'],
                         expected_revision=store.get(conversation['id'])['revision'])
    assert first['undo_id'].startswith('undo_')
    with pytest.raises(Conflict, match='already been undone'):
        service.undo(conversation['id'], anchor['id'],
                     expected_revision=store.get(conversation['id'])['revision'])
    undos = [e for e in store.raw_events(conversation['id']) if e['kind'] == 'undo']
    assert len(undos) == 1


def test_undo_refuses_older_task_even_when_revision_is_current(tmp_path):
    store = make_store(tmp_path)
    cid = seed(store)['id']
    service = BreakpointService(store)
    old = service.record(cid, kind='task-start', session_id='s1')
    store.append(cid, event_id='new:user', kind='user', payload={'text': 'newer turn'})

    with pytest.raises(Conflict, match='latest task'):
        service.undo(cid, old['id'], expected_revision=store.get(cid)['revision'])
    assert store.prepare_resume(cid)['open_user'] == 'newer turn'
    assert not any(e['kind'] == 'undo' for e in store.raw_events(cid))


def test_record_tolerates_non_mapping_resume_and_string_or_non_iterable_lists(tmp_path):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    recorded = service.record(
        cid,
        kind='step',
        session_id='sess-1',
        resume='not-a-mapping',  # type: ignore[arg-type]
        undo_boundaries='bp_should_not_split_chars',  # type: ignore[arg-type]
        completed={'ok_tool_calls': 'call_1', 'files_changed': 123},
        pending={'in_flight_tool_calls': 'call_2'},
    )
    assert recorded['resume']['continuation'] == 'history_only'
    assert recorded['resume']['undo_boundaries'] == []
    assert recorded['completed']['ok_tool_calls'] == []
    assert recorded['completed']['files_changed'] == []
    assert recorded['pending']['in_flight_tool_calls'] == []


def test_undo_plan_rejects_boolean_schema_version_and_tolerates_partial_undo_events(tmp_path):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    bp = service.record(cid, kind='task-start', session_id='sess-1')
    bp_id = bp['id']

    # Corrupt stored breakpoint version to True (which equals 1 in Python).
    with closing(sqlite3.connect(store.path)) as db:
        row = db.execute(
            'SELECT payload_json FROM conversation_events WHERE conversation_id = ? AND event_id = ?',
            (cid, bp_id),
        ).fetchone()
        payload = json.loads(row[0])
        payload['version'] = True
        db.execute(
            'UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
            (json.dumps(payload), cid, bp_id),
        )
        db.commit()

    rev = store.get(cid)['revision']
    with pytest.raises(Unsupported):
        service.undo(cid, bp_id, expected_revision=rev)

    # Restore valid version=1 and insert a partial undo event missing invalidates_through_sequence.
    with closing(sqlite3.connect(store.path)) as db:
        payload['version'] = 1
        db.execute(
            'UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
            (json.dumps(payload), cid, bp_id),
        )
        db.commit()
    store.append(
        cid,
        event_id='undo_partial',
        kind='undo',
        payload={'version': 1, 'id': 'undo_partial', 'undo_of': 'bp_other', 'invalidates_from_sequence': 0},
    )

    rev = store.get(cid)['revision']
    undone = service.undo(cid, bp_id, expected_revision=rev)
    assert undone['undo_of'] == bp_id


@pytest.mark.parametrize('bad_timer', [True, False, float('nan'), float('inf'), float('-inf'), '60'])
def test_breakpoint_hook_rejects_invalid_timer_seconds(tmp_path, bad_timer):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    with pytest.raises(ValueError, match='timer_seconds'):
        BreakpointHook(service, conversation_id=cid, session_id='sess-1', timer_seconds=bad_timer)  # type: ignore[arg-type]


def test_breakpoint_hook_tolerates_malformed_context_iterables(tmp_path):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    hook = BreakpointHook(
        service,
        conversation_id=cid,
        session_id='sess-1',
        get_context=lambda: {
            'ok_tool_calls': 42,
            'files_changed': 'single_string_not_list.py',
            'in_flight': 99,
        },
    )
    res = hook.timer()
    assert res is not None
    assert res['completed']['ok_tool_calls'] == []
    assert res['completed']['files_changed'] == []
    assert res['pending']['in_flight_tool_calls'] == []


def _undo_later_task(store, service, cid):
    first = service.record(cid, kind='task-start', session_id='sess-1')
    second = service.record(cid, kind='task-start', session_id='sess-1')
    service.undo(cid, second['id'], expected_revision=store.get(cid)['revision'])
    undo_event = next(event for event in store.raw_events(cid) if event['kind'] == 'undo')
    assert (undo_event['payload']['invalidates_from_sequence'],
            undo_event['payload']['invalidates_through_sequence']) == (2, 2)
    return first, undo_event


@pytest.mark.parametrize('endpoint', ['invalidates_from_sequence', 'invalidates_through_sequence'])
@pytest.mark.parametrize('bad_bound', [True, False, '2', None, 2.0, [], {}])
def test_malformed_undo_range_cannot_hide_a_later_task(tmp_path, endpoint, bad_bound):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    first, undo_event = _undo_later_task(store, service, cid)
    payload = {**undo_event['payload'], endpoint: bad_bound}
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
                   (json.dumps(payload), cid, undo_event['event_id']))
    with pytest.raises(Conflict, match='Only the latest task'):
        service.undo(cid, first['id'], expected_revision=store.get(cid)['revision'])


def test_valid_undo_range_allows_previous_task(tmp_path):
    store = make_store(tmp_path)
    cid = seed(store)["id"]
    service = BreakpointService(store)
    first, _ = _undo_later_task(store, service, cid)
    result = service.undo(cid, first['id'], expected_revision=store.get(cid)['revision'])
    assert result['undo_of'] == first['id']


@pytest.mark.parametrize('payload', [None, [], 'not-an-object'])
def test_undo_ignores_non_mapping_undo_payload(tmp_path, payload):
    store = make_store(tmp_path)
    cid = seed(store)['id']
    service = BreakpointService(store)
    first, undo_event = _undo_later_task(store, service, cid)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
                   (json.dumps(payload), cid, undo_event['event_id']))
    with pytest.raises(Conflict, match='Only the latest task'):
        service.undo(cid, first['id'], expected_revision=store.get(cid)['revision'])
