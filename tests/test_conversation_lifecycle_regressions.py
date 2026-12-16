"""Regression tests for ConversationRecorder input guards and restart settlement idempotency."""
import uuid

from odessy.application.conversations.lifecycle import (
    ConversationRecorder,
    settle_after_restart,
)
from odessy.application.conversations.service import ConversationService
from odessy.application.conversations.store import ConversationStore


def _make_conversation(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    service = ConversationService(store)
    project = store.create_project('Work')
    conv = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Lifecycle',
    )
    return store, service, conv['id']


def test_settle_after_restart_is_idempotent_for_empty_stream_delta(tmp_path):
    store, _, cid = _make_conversation(tmp_path)
    store.append(cid, event_id='u1', kind='user', payload={'text': 'hi'})
    store.append(cid, event_id='d1', kind='assistant_delta', payload={'text': ''})

    assert settle_after_restart(store) == 1
    assert settle_after_restart(store) == 0
    assert settle_after_restart(store) == 0

    interrupted = [ev for ev in store.raw_events(cid) if ev['kind'] == 'interrupted']
    assert len(interrupted) == 1
    assert interrupted[0]['payload']['text'] == ''


def test_settle_after_restart_guards_non_sequence_tool_calls_and_malformed_payload(tmp_path):
    store, _, cid = _make_conversation(tmp_path)
    store.append(cid, event_id='u1', kind='user', payload={'text': 'run tool'})
    store.append(cid, event_id='c1:call', kind='tool_call', payload={'call_id': 'c1', 'name': 'shell'})
    # Corrupt/legacy interrupted event where tool_calls is a bare string or integer.
    store.append(
        cid,
        event_id='bad-int-1',
        kind='interrupted',
        payload={'reason': 'legacy', 'tool_calls': 'c1'},
    )
    store.append(
        cid,
        event_id='bad-int-2',
        kind='interrupted',
        payload={'reason': 'legacy', 'tool_calls': 123},
    )

    # 'c1' must not be split into characters or crash on int; c1 is still unsettled once.
    assert settle_after_restart(store) == 1
    assert settle_after_restart(store) == 0


def test_recorder_guards_non_mapping_public_event_and_command_output(tmp_path):
    store, service, cid = _make_conversation(tmp_path)
    recorder = ConversationRecorder(service, cid)
    recorder.begin_turn('hello')

    # Non-mapping data must be ignored rather than raising AttributeError.
    recorder.public_event('delta', None)  # type: ignore[arg-type]
    recorder.public_event('tool', ['not-a-mapping'])  # type: ignore[arg-type]

    # Non-mapping command output must not crash.
    safe = recorder.command_output(None)  # type: ignore[arg-type]
    assert safe['stdout'] == ''
    assert safe['stderr'] == ''
    assert safe['truncated'] is False
