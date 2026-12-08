"""Tests for batch candidate approval/rejection and stale pending candidate pruning."""
from __future__ import annotations

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore, Invalid
from odessy.application.memory.service import MemoryService


def _setup(tmp_path, *, clock=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    memory = MemoryService(store, clock=clock) if clock else MemoryService(store)
    return store, project['id'], memory


def test_batch_approve_and_reject_with_partial_error_reporting(tmp_path):
    store, project_id, memory = _setup(tmp_path)
    c1 = memory.propose(project_id, 'Always use pytest.', kind='preference')
    c2 = memory.propose(project_id, 'Staging deploys to eu-west-1.', kind='fact')
    c3 = memory.propose(project_id, 'Temporary scratch note.', kind='task')

    # Approve c1 individually first so batch sees a mix of valid + already-approved.
    memory.approve(project_id, c1['id'])

    approved = memory.batch_candidates(
        project_id, candidate_ids=[c1['id'], c2['id']], action='approve', mode='create')
    assert len(approved['processed']) == 1
    assert approved['processed'][0]['candidate_id'] == c2['id']
    assert len(approved['errors']) == 1
    assert approved['errors'][0]['candidate_id'] == c1['id']
    assert len(memory.list(project_id)) == 2

    rejected = memory.batch_candidates(
        project_id, candidate_ids=[c3['id']], action='reject')
    assert len(rejected['processed']) == 1
    assert rejected['errors'] == []
    assert memory.candidates(project_id, status='pending') == []

    with pytest.raises(Invalid, match='action must be one of'):
        memory.batch_candidates(project_id, candidate_ids=[c3['id']], action='delete')
    store.close()


def test_prune_stale_candidates_removes_old_and_overflow_pending_only(tmp_path):
    now = ['2026-10-01T00:00:00+00:00']
    store, project_id, memory = _setup(tmp_path, clock=lambda: now[0])

    old1 = memory.propose(project_id, 'Stale candidate from October 1.')
    now[0] = '2026-12-04T00:00:00+00:00'
    recent1 = memory.propose(project_id, 'Use PostgreSQL 16 for analytics.')
    now[0] = '2026-12-05T00:00:00+00:00'
    recent2 = memory.propose(project_id, 'Always format Dart files with dart format.')
    now[0] = '2026-12-06T00:00:00+00:00'
    recent3 = memory.propose(project_id, 'Deploy worker fleet to us-west-2.')

    # max_age_days=30 drops old1; max_pending=2 drops oldest remaining (recent1).
    removed = memory.prune_stale_candidates(project_id, max_age_days=30, max_pending=2)
    assert removed == 2

    remaining_ids = {c['id'] for c in memory.candidates(project_id, status='pending')}
    assert remaining_ids == {recent2['id'], recent3['id']}
    assert old1['id'] not in remaining_ids
    assert recent1['id'] not in remaining_ids
    store.close()
