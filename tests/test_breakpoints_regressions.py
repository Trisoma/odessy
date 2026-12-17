"""Regression tests for BreakpointService and BreakpointHook input validation."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest

from odessy.application.breakpoints.service import (
    BreakpointHook,
    BreakpointService,
    Unsupported,
)
from odessy.application.conversations.store import Conflict, ConversationStore

CID = 'a' * 32


def _make_store_and_service(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    project = store.create_project('proj')
    store.create(
        conversation_id=CID,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Test',
    )
    return store, BreakpointService(store)


def test_record_tolerates_non_mapping_resume_and_string_or_non_iterable_lists(tmp_path):
    _store, service = _make_store_and_service(tmp_path)
    recorded = service.record(
        CID,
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
    store, service = _make_store_and_service(tmp_path)
    bp = service.record(CID, kind='task-start', session_id='sess-1')
    bp_id = bp['id']

    # Corrupt stored breakpoint version to True (which equals 1 in Python).
    with closing(sqlite3.connect(store.path)) as db:
        row = db.execute(
            'SELECT payload_json FROM conversation_events WHERE conversation_id = ? AND event_id = ?',
            (CID, bp_id),
        ).fetchone()
        payload = json.loads(row[0])
        payload['version'] = True
        db.execute(
            'UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
            (json.dumps(payload), CID, bp_id),
        )
        db.commit()

    rev = store.get(CID)['revision']
    with pytest.raises(Unsupported):
        service.undo(CID, bp_id, expected_revision=rev)

    # Restore valid version=1 and insert a partial undo event missing invalidates_through_sequence.
    with closing(sqlite3.connect(store.path)) as db:
        payload['version'] = 1
        db.execute(
            'UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
            (json.dumps(payload), CID, bp_id),
        )
        db.commit()
    store.append(
        CID,
        event_id='undo_partial',
        kind='undo',
        payload={'version': 1, 'id': 'undo_partial', 'undo_of': 'bp_other', 'invalidates_from_sequence': 0},
    )

    rev = store.get(CID)['revision']
    undone = service.undo(CID, bp_id, expected_revision=rev)
    assert undone['undo_of'] == bp_id


@pytest.mark.parametrize('bad_timer', [True, False, float('nan'), float('inf'), float('-inf'), '60'])
def test_breakpoint_hook_rejects_invalid_timer_seconds(tmp_path, bad_timer):
    _store, service = _make_store_and_service(tmp_path)
    with pytest.raises(ValueError, match='timer_seconds'):
        BreakpointHook(service, conversation_id=CID, session_id='sess-1', timer_seconds=bad_timer)  # type: ignore[arg-type]


def test_breakpoint_hook_tolerates_malformed_context_iterables(tmp_path):
    _store, service = _make_store_and_service(tmp_path)
    hook = BreakpointHook(
        service,
        conversation_id=CID,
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

def _undo_later_task(store, service):
    first = service.record(CID, kind='task-start', session_id='sess-1')
    second = service.record(CID, kind='task-start', session_id='sess-1')
    service.undo(CID, second['id'], expected_revision=store.get(CID)['revision'])
    undo_event = next(event for event in store.raw_events(CID) if event['kind'] == 'undo')
    assert (undo_event['payload']['invalidates_from_sequence'],
            undo_event['payload']['invalidates_through_sequence']) == (2, 2)
    return first, undo_event


@pytest.mark.parametrize('endpoint', ['invalidates_from_sequence', 'invalidates_through_sequence'])
@pytest.mark.parametrize('bad_bound', [True, False, '2', None, 2.0, [], {}])
def test_malformed_undo_range_cannot_hide_a_later_task(tmp_path, endpoint, bad_bound):
    store, service = _make_store_and_service(tmp_path)
    first, undo_event = _undo_later_task(store, service)
    payload = {**undo_event['payload'], endpoint: bad_bound}
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('UPDATE conversation_events SET payload_json = ? WHERE conversation_id = ? AND event_id = ?',
                   (json.dumps(payload), CID, undo_event['event_id']))
    with pytest.raises(Conflict, match='Only the latest task'):
        service.undo(CID, first['id'], expected_revision=store.get(CID)['revision'])


def test_valid_undo_range_allows_previous_task(tmp_path):
    store, service = _make_store_and_service(tmp_path)
    first, _ = _undo_later_task(store, service)
    result = service.undo(CID, first['id'], expected_revision=store.get(CID)['revision'])
    assert result['undo_of'] == first['id']
