"""Tests that undone turns are excluded from ContextService, summaries, and live memory."""
from __future__ import annotations

from types import SimpleNamespace

from odessy.application.basics_integration import PersistentComposition
from odessy.application.breakpoints.service import BreakpointService
from odessy.application.context.schema import migrate_extensions
from odessy.application.context.service import ContextService
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService
from odessy.runtime.memory import ConversationMemory


class _EmptyRetrieval:
    def retrieve(self, project_id, query, *, limit=5):
        return {'citations': [], 'stale_document_ids': []}


def _make_stack(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('TestProject')
    conv = store.create(
        conversation_id='c' * 32,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Undo sync test',
    )
    memory = MemoryService(store)
    context = ContextService(store, memory=memory, retrieval=_EmptyRetrieval())

    matching = SimpleNamespace(_closed=False, _conversation_id=conv['id'], memory=ConversationMemory())
    unrelated = SimpleNamespace(_closed=False, _conversation_id='d' * 32, memory=ConversationMemory())
    closed = SimpleNamespace(_closed=True, _conversation_id=conv['id'], memory=ConversationMemory())
    unrelated.memory.add('Other user', 'Other answer')
    closed.memory.add('Closed user', 'Closed answer')

    comp = object.__new__(PersistentComposition)
    comp.service = SimpleNamespace(store=store)
    comp.wave2 = SimpleNamespace(context=context)
    comp.app = SimpleNamespace(state=SimpleNamespace(sessions={
        's_match': matching,
        's_other': unrelated,
        's_closed': closed,
    }))

    breakpoints = BreakpointService(store, on_undo=comp.sync_after_undo)
    return store, conv['id'], context, breakpoints, comp, matching, unrelated, closed


def test_production_sync_after_undo_updates_only_matching_open_controller(tmp_path):
    store, cid, context, breakpoints, _, matching, unrelated, closed = _make_stack(tmp_path)

    # Turn 1
    store.append(cid, event_id='t1:user', kind='user', payload={'text': 'Keep turn one'})
    store.append(cid, event_id='t1:assistant', kind='assistant', payload={'text': 'Answer one'})
    matching.memory.add('Keep turn one', 'Answer one')

    # Turn 2 (with task-start breakpoint)
    store.append(cid, event_id='t2:user', kind='user', payload={'text': 'Secret mistake turn two'})
    bp = breakpoints.record(
        cid,
        kind='task-start',
        session_id='s_match',
        turn_id='t2',
        user_prompt='Secret mistake turn two',
    )
    store.append(cid, event_id='t2:assistant', kind='assistant', payload={'text': 'Wrong answer two'})
    matching.memory.add('Secret mistake turn two', 'Wrong answer two')

    before = context.prepare(cid, query='next question')
    assert [t.user for t in before.turns] == ['Keep turn one', 'Secret mistake turn two']

    rev = store.get(cid)['revision']
    breakpoints.undo(cid, bp['id'], expected_revision=rev)

    # Only matching open controller changed; unrelated and closed controllers stay untouched
    assert [t.user for t in matching.memory.turns] == ['Keep turn one']
    assert [t.user for t in unrelated.memory.turns] == ['Other user']
    assert [t.user for t in closed.memory.turns] == ['Closed user']

    after = context.prepare(cid, query='next question')
    assert [t.user for t in after.turns] == ['Keep turn one']
    assert 'Secret mistake' not in after.summary


def test_sync_after_undo_rebuilds_memory_even_if_summary_invalidation_fails(tmp_path):
    store, cid, context, breakpoints, _, matching, _, _ = _make_stack(tmp_path)

    store.append(cid, event_id='t1:user', kind='user', payload={'text': 'Turn one'})
    store.append(cid, event_id='t1:assistant', kind='assistant', payload={'text': 'Answer one'})
    matching.memory.add('Turn one', 'Answer one')

    store.append(cid, event_id='t2:user', kind='user', payload={'text': 'Undone turn two'})
    bp = breakpoints.record(cid, kind='task-start', session_id='s_match', turn_id='t2')
    store.append(cid, event_id='t2:assistant', kind='assistant', payload={'text': 'Answer two'})
    matching.memory.add('Undone turn two', 'Answer two')

    def boom(*args, **kwargs):
        raise RuntimeError('simulated summary DB error')

    context.invalidate_summaries_from = boom  # type: ignore[method-assign]

    rev = store.get(cid)['revision']
    breakpoints.undo(cid, bp['id'], expected_revision=rev)

    # Even though summary invalidation raised, live memory must still have dropped turn 2
    assert [t.user for t in matching.memory.turns] == ['Turn one']


def test_invalidate_summaries_deletes_rows_and_clears_usage_at_inclusive_boundary(tmp_path):
    store, cid, context, _, _, _, _, _ = _make_stack(tmp_path)

    for i in range(1, 6):
        tid = f't{i}'
        store.append(cid, event_id=f'{tid}:user', kind='user', payload={'text': f'User turn {i}'})
        store.append(cid, event_id=f'{tid}:assistant', kind='assistant', payload={'text': f'Assistant turn {i}'})

    context.prepare(cid, query='populate summary and usage')
    with store.connection() as db:
        summary_row = db.execute(
            'SELECT through_sequence FROM context_summaries WHERE conversation_id = ?', (cid,)
        ).fetchone()
        assert summary_row is not None
        through = summary_row['through_sequence']
        assert db.execute('SELECT 1 FROM context_usage WHERE conversation_id = ?', (cid,)).fetchone() is not None

    # Inclusive threshold: from_sequence == through_sequence must delete the summary and usage rows
    deleted = context.invalidate_summaries_from(cid, through)
    assert deleted == 1
    with store.connection() as db:
        assert db.execute('SELECT COUNT(*) FROM context_summaries WHERE conversation_id = ?', (cid,)).fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM context_usage WHERE conversation_id = ?', (cid,)).fetchone()[0] == 0


def test_checkpoint_summary_after_undo_stays_atomic_and_stable(tmp_path, monkeypatch):
    store, cid, context, breakpoints, _, _, _, _ = _make_stack(tmp_path)
    try:
        for i in range(9):
            store.append(cid, event_id=f't{i}:user', kind='user', payload={'text': f'User {i}'})
            if i == 8:
                breakpoint = breakpoints.record(
                    cid, kind='task-start', session_id='s_match', turn_id=f't{i}')
            store.append(cid, event_id=f't{i}:assistant', kind='assistant',
                         payload={'text': f'Answer {i}'})
        before = context.summarize(cid)
        assert 'User 5' in before['text']
        breakpoints.undo(cid, breakpoint['id'],
                         expected_revision=store.get(cid)['revision'])

        # Reading through raw_events would escape the serialized write transaction.
        def outside_transaction(*args, **kwargs):
            raise AssertionError('summary events must be read inside the write transaction')
        with monkeypatch.context() as patch:
            patch.setattr(store, 'raw_events', outside_transaction)
            after = context.summarize(cid)
        assert after['through_sequence'] < before['through_sequence']
        assert 'User 2' in after['text']
        assert 'User 3' not in after['text']
        prepared = context.prepare(cid, query='next question')
        assert [turn.user for turn in prepared.turns] == [f'User {i}' for i in range(3, 8)]
        assert context.summarize(cid)['id'] == after['id']

        checkpoint = None
        for i in range(2):
            store.append(cid, event_id=f'new-u{i}', kind='user',
                         payload={'text': f'New user {i}'})
            store.append(cid, event_id=f'new-a{i}', kind='assistant',
                         payload={'text': f'New answer {i}'})
            summary = context.summarize(cid)
            if checkpoint is None:
                checkpoint = summary
            assert summary['id'] == checkpoint['id']
            prepared = context.prepare(cid, query='next question')
            assert prepared.summary == checkpoint['text']
            assert all(turn.user not in ('User 8',)
                       for turn in prepared.turns)
    finally:
        store.close()
