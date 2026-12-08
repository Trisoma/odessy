"""Tests for propose-only memory.propose tool and upgraded conflict detection."""
from __future__ import annotations

import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore, Invalid
from odessy.application.memory.service import MemoryService
from odessy.application.memory.tool import MEMORY_PROPOSE_TOOL_NAME, MemoryProposeTool
from odessy.tools.catalog import MEMORY_TOOLS


def _setup(tmp_path, *, embedding_fn=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conversation = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        title='Chat',
        engine='legacy',
        profile='default',
    )
    return store, project['id'], conversation['id'], MemoryService(store, embedding_fn=embedding_fn)


def test_memory_propose_tool_only_writes_pending_candidates(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)
    tool = MemoryProposeTool(memory, lambda: (project_id, cid))

    assert MEMORY_PROPOSE_TOOL_NAME in MEMORY_TOOLS
    assert tool.definition()['name'] == 'memory.propose'
    assert not hasattr(tool, 'approve')
    assert not hasattr(tool, 'create')
    assert not hasattr(tool, 'delete')

    res = tool.execute({
        'text': 'Always run pytest before merging PRs.',
        'kind': 'preference',
        'confidence': 0.9,
    })
    assert res['status'] == 'pending'
    assert res['candidate']['kind'] == 'preference'
    assert memory.list(project_id) == []
    assert len(memory.candidates(project_id, status='pending')) == 1

    # Duplicate proposal returns duplicate status instead of crashing.
    dup = tool.execute({
        'text': 'Always run pytest before merging PRs.',
        'kind': 'preference',
    })
    assert dup['status'] == 'duplicate'
    assert dup['candidate'] is None

    # Unknown arguments are rejected.
    with pytest.raises(Invalid, match='Unsupported argument'):
        tool.execute({'text': 'foo', 'auto_approve': True})
    store.close()


def test_topic_and_polarity_conflict_detection_enables_replace(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)

    # Approve an initial preference fact.
    first = memory.propose(project_id, 'Always use tabs for Python indentation.', kind='preference', conversation_id=cid)
    approved = memory.approve(project_id, first['id'])
    old_fact_id = approved['fact']['id']

    # Propose a polarity-flipped preference on the same topic.
    flipped = memory.propose(project_id, 'Never use tabs for Python indentation.', kind='preference', conversation_id=cid)
    assert flipped['conflict_with'] == old_fact_id

    replaced = memory.approve(project_id, flipped['id'], mode='replace')
    assert replaced['fact']['id'] == old_fact_id
    assert replaced['fact']['text'] == 'Never use tabs for Python indentation.'
    assert len(memory.list(project_id)) == 1
    store.close()


def test_cjk_topic_conflict_detection_catches_target_change(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)

    first = memory.propose(project_id, '默认部署环境是 staging-eu', kind='fact', conversation_id=cid)
    old_fact_id = memory.approve(project_id, first['id'])['fact']['id']

    second = memory.propose(project_id, '默认部署环境是 prod-us', kind='fact', conversation_id=cid)
    assert second['conflict_with'] == old_fact_id

    # Unrelated kind does not falsely conflict.
    other = memory.propose(project_id, '记得更新发布日志', kind='task', conversation_id=cid)
    assert other['conflict_with'] is None
    store.close()


def test_optional_embedding_conflict_detection(tmp_path):
    vectors = {
        'Use yarn for frontend packages.': [1.0, 0.0, 0.0],
        'Switch JS package manager to pnpm.': [0.95, 0.1, 0.0],
        'Backend database is PostgreSQL.': [0.0, 1.0, 0.0],
    }
    store, project_id, cid, memory = _setup(tmp_path, embedding_fn=lambda t: vectors.get(t))

    first = memory.propose(project_id, 'Use yarn for frontend packages.', kind='preference', conversation_id=cid)
    old_fact_id = memory.approve(project_id, first['id'])['fact']['id']

    # Zero lexical overlap, caught by semantic cosine similarity >= 0.82.
    semantic_dup = memory.propose(project_id, 'Switch JS package manager to pnpm.', kind='preference', conversation_id=cid)
    assert semantic_dup['conflict_with'] == old_fact_id

    unrelated = memory.propose(project_id, 'Backend database is PostgreSQL.', kind='preference', conversation_id=cid)
    assert unrelated['conflict_with'] is None
    store.close()
