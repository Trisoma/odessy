"""Memory candidates: inert until approved, and ranked when injected.

The invariant these tests protect is the one that lets a model propose memory at all:
a candidate is invisible to context until someone approves it.
"""
import asyncio
import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore, Conflict, Invalid
from odessy.application.memory.service import CONFLICT_RATIO, MemoryService


def setup(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    return store, project['id'], MemoryService(store)


def test_a_candidate_is_invisible_to_context_until_approved(tmp_path):
    store, project_id, memory = setup(tmp_path)

    candidate = memory.propose(project_id, 'Prefers tests before implementation.')

    assert candidate['status'] == 'pending'
    assert memory.candidates(project_id, status='pending') == [candidate]
    # Nothing a prepared request reads can see it yet.
    assert memory.select_for_query(project_id, 'tests') == []
    assert memory.list(project_id) == []
    store.close()


def test_approval_makes_exactly_one_fact(tmp_path):
    store, project_id, memory = setup(tmp_path)
    candidate = memory.propose(project_id, 'Prefers tests before implementation.')

    approved = memory.approve(project_id, candidate['id'])

    assert approved['candidate']['status'] == 'approved'
    facts = memory.list(project_id)
    assert [fact['text'] for fact in facts] == ['Prefers tests before implementation.']
    assert facts[0]['source'] == 'extracted'
    assert memory.select_for_query(project_id, 'tests')[0]['text'] == facts[0]['text']
    store.close()


def test_approving_twice_is_refused(tmp_path):
    store, project_id, memory = setup(tmp_path)
    candidate = memory.propose(project_id, 'Uses ruff for linting.')
    memory.approve(project_id, candidate['id'])

    with pytest.raises(Conflict, match='already approved'):
        memory.approve(project_id, candidate['id'])
    assert len(memory.list(project_id)) == 1
    store.close()


def test_rejection_keeps_the_candidate_out_of_context(tmp_path):
    store, project_id, memory = setup(tmp_path)
    candidate = memory.propose(project_id, 'Uses tabs, not spaces.')

    rejected = memory.reject(project_id, candidate['id'])

    assert rejected['status'] == 'rejected'
    assert memory.list(project_id) == []
    assert memory.select_for_query(project_id, 'tabs') == []
    store.close()


def test_secrets_are_redacted_before_a_candidate_is_stored(tmp_path):
    store, project_id, memory = setup(tmp_path)

    candidate = memory.propose(project_id, 'Deploy key is sk-abcdef1234567890abcdef')

    assert 'sk-abcdef1234567890abcdef' not in candidate['text']
    store.close()


def test_a_near_duplicate_is_stored_as_a_conflict(tmp_path):
    store, project_id, memory = setup(tmp_path)
    memory.create(project_id, 'Prefers tests before implementation.')

    candidate = memory.propose(project_id, 'Prefers tests before implementation')

    assert candidate['conflict_with'] is not None
    store.close()


def test_an_unrelated_proposal_has_no_conflict(tmp_path):
    store, project_id, memory = setup(tmp_path)
    memory.create(project_id, 'Prefers tests before implementation.')

    assert memory.propose(project_id, 'Deploys on Fridays.')['conflict_with'] is None
    store.close()


def test_candidate_input_is_validated(tmp_path):
    store, project_id, memory = setup(tmp_path)
    with pytest.raises(Invalid, match='kind'):
        memory.propose(project_id, 'text', kind='nonsense')
    with pytest.raises(Invalid, match='confidence'):
        memory.propose(project_id, 'text', confidence=1.5)
    with pytest.raises(Invalid, match='status'):
        memory.candidates(project_id, status='later')
    store.close()


def test_facts_about_the_question_are_injected_first(tmp_path):
    store, project_id, memory = setup(tmp_path)
    for text in ('Deploys on Fridays.', 'Prefers pytest over unittest.',
                 'Deploy uses the staging cluster.', 'Uses ruff for linting.'):
        memory.create(project_id, text)

    selected = memory.select_for_query(project_id, 'how do we deploy?', limit=2)

    # The two deploy facts fit the budget; the pytest and ruff ones do not, even
    # though they are just as recent.
    assert {fact['text'] for fact in selected} == {'Deploys on Fridays.',
                                                   'Deploy uses the staging cluster.'}
    store.close()


def test_selection_still_respects_the_limit_and_disabled_facts(tmp_path):
    store, project_id, memory = setup(tmp_path)
    kept = memory.create(project_id, 'Prefers pytest over unittest.')
    hidden = memory.create(project_id, 'Deploy uses the staging cluster.')
    memory.patch(project_id, hidden['id'], expected_revision=hidden['revision'],
                 enabled=False)

    selected = memory.select_for_query(project_id, 'deploy pytest', limit=10)

    assert [fact['id'] for fact in selected] == [kept['id']]
    store.close()


def test_a_candidate_from_another_project_is_not_found(tmp_path):
    store, project_id, memory = setup(tmp_path)
    other = store.create_project('Other')['id']
    candidate = memory.propose(project_id, 'Prefers tests.')

    with pytest.raises(Exception):
        memory.approve(other, candidate['id'])
    store.close()


def test_pending_and_rejected_candidates_never_enter_prepared_prompts(tmp_path):
    from test_context_service import setup as context_setup

    store, project, conversation, _, memory, _, context = context_setup(tmp_path)
    pending = memory.propose(project['id'], 'pending-only-marker')
    rejected = memory.propose(project['id'], 'rejected-only-marker')
    approved = memory.propose(project['id'], 'approved-only-marker')
    memory.reject(project['id'], rejected['id'])
    memory.approve(project['id'], approved['id'])
    prepared = context.prepare(conversation['id'], query='marker')
    assert [fact['text'] for fact in prepared.facts] == ['approved-only-marker']
    assert 'pending-only-marker' not in repr(prepared)
    assert 'rejected-only-marker' not in repr(prepared)
    assert memory.candidates(project['id'], status='pending')[0]['id'] == pending['id']
    with pytest.raises(Conflict, match='already rejected'):
        memory.approve(project['id'], rejected['id'])
    assert len(memory.list(project['id'])) == 1
    store.close()


def test_concurrent_approvals_create_exactly_one_fact(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import threading

    store, project_id, memory = setup(tmp_path)
    candidate = memory.propose(project_id, 'Concurrent approval marker')
    second_store = ConversationStore(tmp_path / 'conversations.sqlite3')
    second_memory = MemoryService(second_store)
    barrier = threading.Barrier(2)

    def approve(service):
        barrier.wait(timeout=5)
        try:
            service.approve(project_id, candidate['id'])
            return 'approved'
        except Conflict:
            return 'conflict'

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(approve, [memory, second_memory]))
    assert sorted(outcomes) == ['approved', 'conflict']
    assert len(memory.list(project_id)) == 1
    second_store.close()
    store.close()


def test_approval_respects_saved_fact_limit_and_leaves_candidate_pending(tmp_path, monkeypatch):
    monkeypatch.setattr('odessy.application.memory.service.PROJECT_LIMIT', 1)
    store, project_id, memory = setup(tmp_path)
    memory.create(project_id, 'Existing fact')
    candidate = memory.propose(project_id, 'Proposed fact')
    with pytest.raises(Conflict, match='too many saved memory facts'):
        memory.approve(project_id, candidate['id'])
    assert memory.candidates(project_id)[0]['status'] == 'pending'
    assert len(memory.list(project_id)) == 1
    store.close()
