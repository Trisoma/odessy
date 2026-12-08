"""Tests for CJK memory retrieval, pending candidate deduplication, and conflict replacement."""
from __future__ import annotations

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import Conflict, ConversationStore
from odessy.application.memory.service import MemoryService


def _make_memory(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('CJKProject')
    conv = store.create(
        conversation_id='a' * 32,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Memory test',
    )
    return store, project['id'], conv['id'], MemoryService(store)


def test_cjk_query_ranks_relevant_chinese_facts_first(tmp_path):
    _, pid, _, memory = _make_memory(tmp_path)
    old_relevant = memory.create(pid, '生产环境的部署端口是 8080，使用 nginx 反向代理')
    memory.create(pid, '今天下午三点开周会讨论设计稿')
    memory.create(pid, '单元测试命令是 pytest -q')

    selected = memory.select_for_query(pid, '帮我查一下部署环境的端口配置')
    assert selected[0]['id'] == old_relevant['id']


def test_propose_rejects_near_duplicate_pending_candidate(tmp_path):
    _, pid, cid, memory = _make_memory(tmp_path)
    memory.propose(pid, 'Always run pytest before opening a pull request', kind='preference', conversation_id=cid)
    with pytest.raises(Conflict, match='pending memory candidate'):
        memory.propose(pid, 'Always run pytest before opening a pull request!', kind='preference', conversation_id=cid)


def test_approve_replace_updates_conflicting_fact_and_preserves_metadata(tmp_path):
    _, pid, cid, memory = _make_memory(tmp_path)
    original = memory.create(pid, 'Default deployment port for odessy service is 8080')

    candidate = memory.propose(
        pid,
        'Default deployment port for odessy service is 8081',
        kind='preference',
        conversation_id=cid,
    )
    assert candidate['conflict_with'] == original['id']

    result = memory.approve(pid, candidate['id'], mode='replace')
    assert result['candidate']['status'] == 'approved'
    assert result['fact']['id'] == original['id']
    assert result['fact']['text'] == 'Default deployment port for odessy service is 8081'
    assert result['fact']['revision'] == 1
    assert result['fact']['kind'] == 'preference'
    assert result['fact']['conversation_id'] == cid

    # Still only one fact in the project (no duplicate created)
    all_facts = memory.list(pid)
    assert len(all_facts) == 1
    assert all_facts[0]['id'] == original['id']
