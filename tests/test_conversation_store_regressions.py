"""Regression tests for cursor field validation and expected_revision typing in ConversationStore."""
import uuid

import pytest

from odessy.application.conversations.store import (
    Conflict,
    ConversationStore,
    Invalid,
    _encode_cursor,
)


def _make_store(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    project = store.create_project('Work')
    conversation = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Alpha',
    )
    return store, project, conversation


def test_list_rejects_int_archived_scope_and_malformed_cursor_fields(tmp_path):
    store, project, conversation = _make_store(tmp_path)
    valid_id = conversation['id']
    valid_ts = conversation['updated_at']

    # Integer 0/1 must not match boolean archived scope in Python.
    int_archived_cursor = _encode_cursor({
        'project_id': project['id'],
        'archived': 0,
        'pinned': 0,
        'updated_at': valid_ts,
        'id': valid_id,
    })
    with pytest.raises(Conflict):
        store.list(project_id=project['id'], archived=False, cursor=int_archived_cursor)

    malformed_payloads = [
        {'project_id': project['id'], 'archived': False},
        {'project_id': project['id'], 'archived': False, 'pinned': True, 'updated_at': valid_ts, 'id': valid_id},
        {'project_id': project['id'], 'archived': False, 'pinned': 2, 'updated_at': valid_ts, 'id': valid_id},
        {'project_id': project['id'], 'archived': False, 'pinned': ['bad'], 'updated_at': valid_ts, 'id': valid_id},
        {'project_id': project['id'], 'archived': False, 'pinned': 0, 'updated_at': 123, 'id': valid_id},
        {'project_id': project['id'], 'archived': False, 'pinned': 0, 'updated_at': '', 'id': valid_id},
        {'project_id': project['id'], 'archived': False, 'pinned': 0, 'updated_at': valid_ts, 'id': 'not-a-hex-id'},
        {'project_id': project['id'], 'archived': False, 'pinned': 0, 'updated_at': valid_ts, 'id': {'bad': 1}},
    ]
    for payload in malformed_payloads:
        with pytest.raises(Invalid, match='Invalid cursor'):
            store.list(project_id=project['id'], archived=False, cursor=_encode_cursor(payload))


def test_search_rejects_missing_or_malformed_cursor_fields(tmp_path):
    store, project, conversation = _make_store(tmp_path)
    store.append(conversation['id'], event_id='u1', kind='user', payload={'text': 'needle one'})
    store.append(conversation['id'], event_id='u2', kind='user', payload={'text': 'needle two'})

    malformed_payloads = [
        {'query': 'needle', 'project_id': project['id']},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': conversation['id']},
        {'query': 'needle', 'project_id': project['id'], 'sequence': 1},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': 123, 'sequence': 1},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': 'bad-id', 'sequence': 1},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': conversation['id'], 'sequence': True},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': conversation['id'], 'sequence': '1'},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': conversation['id'], 'sequence': -1},
        {'query': 'needle', 'project_id': project['id'], 'conversation_id': conversation['id'], 'sequence': [1]},
    ]
    for payload in malformed_payloads:
        with pytest.raises(Invalid, match='Invalid cursor'):
            store.search(query='needle', project_id=project['id'], cursor=_encode_cursor(payload))


def test_append_rejects_bool_and_invalid_expected_revision(tmp_path):
    store, _, conversation = _make_store(tmp_path)
    for bad_revision in (False, True, -1, '0', 1.5):
        with pytest.raises(Invalid, match='expected_revision'):
            store.append(
                conversation['id'],
                event_id=f'ev-{bad_revision!r}',
                kind='user',
                payload={'text': 'hello'},
                expected_revision=bad_revision,  # type: ignore[arg-type]
            )
    assert store.get(conversation['id'])['revision'] == 0
