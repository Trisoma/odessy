"""Tests for global user memory scope, kind-aware ranking, last_used_at, and task TTL."""
from __future__ import annotations

import pytest

from odessy.application.context.schema import EXTENSION_VERSION, migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService


def _setup(tmp_path, *, clock=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    p1 = store.create_project('Project Alpha')
    p2 = store.create_project('Project Beta')
    memory = MemoryService(store, clock=clock) if clock else MemoryService(store)
    return store, p1['id'], p2['id'], memory


def test_global_preference_is_reused_across_projects(tmp_path):
    store, p1, p2, memory = _setup(tmp_path)

    cand = memory.propose(None, 'Always answer concisely in Chinese.', kind='preference', scope='global')
    assert cand['scope'] == 'global'
    assert cand['project_id'] is None
    approved = memory.approve(None, cand['id'], scope='global')
    assert approved['fact']['scope'] == 'global'

    memory.create(p1, 'Project Alpha uses FastAPI.', kind='fact')
    memory.create(p2, 'Project Beta uses Rust.', kind='fact')

    sel_p1 = memory.select_for_query(p1, 'FastAPI')
    sel_p2 = memory.select_for_query(p2, 'Rust')
    assert any('Chinese' in f['text'] for f in sel_p1)
    assert any('Chinese' in f['text'] for f in sel_p2)
    assert not any('Rust' in f['text'] for f in sel_p1)
    assert not any('FastAPI' in f['text'] for f in sel_p2)
    store.close()


def test_preferences_rank_before_facts_and_expired_tasks_are_excluded(tmp_path):
    now = ['2026-12-06T12:00:00+00:00']
    store, p1, _p2, memory = _setup(tmp_path, clock=lambda: now[0])

    pref = memory.create(p1, 'Always write type annotations.', kind='preference')
    fact = memory.create(p1, 'Database runs on PostgreSQL 16.', kind='fact')
    active_task = memory.create(
        p1, 'Follow up on PostgreSQL 16 index migration.',
        kind='task', expires_at='2026-12-10T00:00:00+00:00')
    expired_task = memory.create(
        p1, 'Old PostgreSQL 16 hotfix task.',
        kind='task', expires_at='2026-12-01T00:00:00+00:00')

    selected = memory.select_for_query(p1, 'PostgreSQL 16')
    ids = [item['id'] for item in selected]
    # Preference is pinned first even though query matches PostgreSQL 16.
    assert ids[0] == pref['id']
    assert fact['id'] in ids
    assert active_task['id'] in ids
    assert expired_task['id'] not in ids

    # Selecting facts updates last_used_at.
    refreshed = {item['id']: item for item in memory.list(p1)}
    assert refreshed[pref['id']]['last_used_at'] == now[0]
    assert refreshed[expired_task['id']]['last_used_at'] is None
    store.close()


def test_schema_version_is_4_and_global_crud_works(tmp_path):
    store, _p1, _p2, memory = _setup(tmp_path)
    with store.connection() as db:
        ver = db.execute("SELECT version FROM schema_extensions WHERE name = 'memory'").fetchone()[0]
        assert ver == EXTENSION_VERSION == 4

    created = memory.create(None, 'Prefer 2-space indentation in YAML.', kind='preference', scope='global')
    assert created['scope'] == 'global'
    assert len(memory.list(None, scope='global')) == 1

    patched = memory.patch(None, created['id'], expected_revision=0,
                           text='Prefer 2-space indentation in YAML and JSON.', scope='global')
    assert patched['revision'] == 1

    memory.delete(None, created['id'], expected_revision=1, scope='global')
    assert memory.list(None, scope='global') == []
    store.close()


@pytest.mark.parametrize('scope', ['project', 'global'])
@pytest.mark.parametrize('detection', ['topic', 'embedding'])
def test_scoped_conflict_detection_preserves_candidate_ttl(tmp_path, scope, detection):
    store, p1, p2, _memory = _setup(tmp_path)
    if detection == 'topic':
        original = '默认部署环境是 staging-eu'
        replacement = '默认部署环境是 prod-us'
        embedding_fn = None
    else:
        original = 'Use yarn for frontend packages.'
        replacement = 'Switch JS package manager to pnpm.'
        vectors = {original: [1.0, 0.0], replacement: [0.95, 0.1]}
        embedding_fn = vectors.get
    memory = MemoryService(store, embedding_fn=embedding_fn)
    project_id = p1 if scope == 'project' else None
    other_id = None if scope == 'project' else p1
    other_scope = 'global' if scope == 'project' else 'project'
    expires_at = '2030-01-01T00:00:00+00:00'
    try:
        memory.create(other_id, original, kind='task', scope=other_scope)
        memory.create(p2, original, kind='task')
        isolated = memory.propose(
            project_id, replacement, kind='task', scope=scope, expires_at=expires_at)
        assert isolated['conflict_with'] is None
        memory.reject(project_id, isolated['id'], scope=scope)

        fact = memory.create(project_id, original, kind='task', scope=scope)
        candidate = memory.propose(
            project_id, replacement, kind='task', scope=scope, expires_at=expires_at)
        assert candidate['conflict_with'] == fact['id']
        assert candidate['project_id'] == project_id
        assert candidate['scope'] == scope
        assert candidate['expires_at'] == expires_at

        approved = memory.approve(project_id, candidate['id'], mode='replace', scope=scope)
        assert approved['fact']['id'] == fact['id']
        assert approved['fact']['text'] == replacement
        assert approved['fact']['scope'] == scope
        assert approved['fact']['expires_at'] == expires_at
        assert len(memory.list(project_id, scope=scope)) == 1
        assert len(memory.list(other_id, scope=other_scope)) == 1
        assert len(memory.list(p2)) == 1
    finally:
        store.close()
