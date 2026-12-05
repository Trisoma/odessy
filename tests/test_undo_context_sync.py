"""Tests that undone turns are excluded from ContextService, summaries, and live memory."""
from __future__ import annotations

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
    live_memory = ConversationMemory()

    def _on_undo(cid, undo_payload):
        context.invalidate_summaries_from(cid, undo_payload.get('invalidates_from_sequence', 0))
        resumed = store.prepare_resume(cid)
        live_memory.clear()
        for turn in resumed['turns']:
            live_memory.add(turn['user'], turn['assistant'])

    breakpoints = BreakpointService(store, on_undo=_on_undo)
    return store, conv['id'], context, breakpoints, live_memory


def test_context_prepare_and_summary_exclude_undone_turn(tmp_path):
    store, cid, context, breakpoints, live_memory = _make_stack(tmp_path)

    # Turn 1
    store.append(cid, event_id='t1:user', kind='user', payload={'text': 'Keep turn one'})
    store.append(cid, event_id='t1:assistant', kind='assistant', payload={'text': 'Answer one'})
    live_memory.add('Keep turn one', 'Answer one')

    # Turn 2 (with task-start breakpoint)
    store.append(cid, event_id='t2:user', kind='user', payload={'text': 'Secret mistake turn two'})
    bp = breakpoints.record(
        cid,
        kind='task-start',
        session_id='sess1',
        turn_id='t2',
        user_prompt='Secret mistake turn two',
    )
    store.append(cid, event_id='t2:assistant', kind='assistant', payload={'text': 'Wrong answer two'})
    live_memory.add('Secret mistake turn two', 'Wrong answer two')

    # Before undo, turn 2 is visible
    before = context.prepare(cid, query='next question')
    assert [t.user for t in before.turns] == ['Keep turn one', 'Secret mistake turn two']

    # Undo turn 2
    rev = store.get(cid)['revision']
    breakpoints.undo(cid, bp['id'], expected_revision=rev)

    # After undo, ContextService.prepare and live_memory must exclude turn 2
    after = context.prepare(cid, query='next question')
    assert [t.user for t in after.turns] == ['Keep turn one']
    assert 'Secret mistake' not in after.summary
    assert [t.user for t in live_memory.turns] == ['Keep turn one']


def test_undo_invalidates_persisted_summary(tmp_path):
    store, cid, context, breakpoints, _ = _make_stack(tmp_path)

    # Create 5 turns so turn 1 and turn 2 get summarized (RECENT_TURNS = 3)
    bps = []
    for i in range(1, 6):
        tid = f't{i}'
        store.append(cid, event_id=f'{tid}:user', kind='user', payload={'text': f'User turn {i}'})
        bp = breakpoints.record(cid, kind='task-start', session_id='sess1', turn_id=tid)
        bps.append(bp)
        store.append(cid, event_id=f'{tid}:assistant', kind='assistant', payload={'text': f'Assistant turn {i}'})

    prepared_before = context.prepare(cid, query='check summary')
    assert 'User turn 1' in prepared_before.summary
    assert 'User turn 2' in prepared_before.summary

    # Undo the latest turn (turn 5)
    rev = store.get(cid)['revision']
    breakpoints.undo(cid, bps[-1]['id'], expected_revision=rev)

    # Turn 5 must not appear in turns or summary; summary now covers only turn 1
    prepared_after = context.prepare(cid, query='check summary again')
    assert all('User turn 5' not in t.user for t in prepared_after.turns)
    assert 'User turn 5' not in prepared_after.summary
    assert 'User turn 1' in prepared_after.summary
    assert [t.user for t in prepared_after.turns] == ['User turn 2', 'User turn 3', 'User turn 4']
