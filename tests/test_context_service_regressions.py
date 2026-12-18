"""Regression tests for ContextService empty summary recording, budget validation, and corrupt payloads."""
import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.context.service import ContextService
from odessy.application.conversations.store import ConversationStore, Invalid


class _EmptyMemory:
    def select_for_query(self, project_id, query):
        return []


class _EmptyRetrieval:
    def retrieve(self, project_id, query, *, limit=5):
        return {'citations': [], 'stale_document_ids': []}


def _make_context(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conv = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Context',
    )
    service = ContextService(store, memory=_EmptyMemory(), retrieval=_EmptyRetrieval())
    return store, service, conv['id']


def test_prepare_clears_recorded_summary_when_summary_text_is_empty(tmp_path):
    store, service, cid = _make_context(tmp_path)
    for idx in range(1, 5):
        store.append(cid, event_id=f'u{idx}', kind='user', payload={'text': f'user {idx}'})
        store.append(cid, event_id=f'a{idx}', kind='assistant', payload={'text': f'assistant {idx}'})

    # Seed the extractive summary row, then blank its text to simulate an empty persisted summary.
    summary = service.summarize(cid)
    assert summary is not None
    with store.connection() as db, db:
        db.execute('UPDATE context_summaries SET text = ? WHERE id = ?', ('', summary['id']))

    prepared = service.prepare(cid, query='follow up', max_chars=2048)
    assert prepared.summary == ''
    used = service.get_used(cid)
    assert used['method'] == 'none'
    assert used['summary'] is None


def test_near_input_budget_validates_conversation_id_and_input_tokens(tmp_path):
    _, service, cid = _make_context(tmp_path)

    with pytest.raises(Invalid, match='conversation_id'):
        service.near_input_budget('bad-id', input_tokens=1000)

    for bad_tokens in (0, -50, False, True, '1000', None):
        with pytest.raises(Invalid, match='input_tokens'):
            service.near_input_budget(cid, input_tokens=bad_tokens)  # type: ignore[arg-type]


def test_summarize_skips_corrupt_event_payload_json(tmp_path):
    store, service, cid = _make_context(tmp_path)
    for idx in range(1, 5):
        store.append(cid, event_id=f'u{idx}', kind='user', payload={'text': f'question {idx}'})
        store.append(cid, event_id=f'a{idx}', kind='assistant', payload={'text': f'answer {idx}'})

    # Inject a corrupt activity row with non-JSON payload directly into SQLite.
    with store.connection() as db, db:
        db.execute(
            'INSERT INTO conversation_events '
            '(conversation_id, sequence, event_id, kind, payload_json, created_at) '
            'VALUES (?,?,?,?,?,?)',
            (cid, 99, 'corrupt-1', 'activity', '{not valid json', '2026-01-01T00:00:00Z'),
        )

    summary = service.summarize(cid)
    assert summary is not None
    assert 'question 1' in summary['text']
