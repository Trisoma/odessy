"""Tests for cache-stable memory rendering, CJK token budgeting, and semantic summary refresh."""
from __future__ import annotations

import asyncio
import time

import pytest

from odessy.application.context.render import history, stable_text
from odessy.application.context.schema import migrate_extensions
from odessy.application.context.service import (
    ContextService,
    METHOD,
    SEMANTIC_METHOD,
    build_model_summarizer,
    estimate_tokens,
)
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService


@pytest.fixture
def anyio_backend():
    return 'asyncio'


class _EmptyRetrieval:
    def retrieve(self, project_id, query, *, limit=5):
        return {'citations': [], 'stale_document_ids': []}


def _make_context(tmp_path, *, summarizer=None):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('CacheProject')
    conv = store.create(
        conversation_id='d' * 32,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Cache stability test',
    )
    memory = MemoryService(store)
    context = ContextService(store, memory=memory, retrieval=_EmptyRetrieval(), summarizer=summarizer)
    return store, project['id'], conv['id'], memory, context


def test_stable_prefix_stays_byte_identical_across_different_queries(tmp_path):
    _, pid, cid, memory, context = _make_context(tmp_path)
    memory.create(pid, 'Alpha deployment uses port 8080')
    memory.create(pid, 'Beta database runs on PostgreSQL 16')

    p1 = context.prepare(cid, query='Tell me about Alpha port')
    p2 = context.prepare(cid, query='Tell me about Beta PostgreSQL')

    # select_for_query ranks differently per query, but stable_text stays byte-identical
    assert p1.facts[0]['text'] != p2.facts[0]['text']
    assert stable_text(p1) == stable_text(p2)
    turns1, end1 = history(p1)
    turns2, end2 = history(p2)
    assert turns1[:end1] == turns2[:end2]


def test_context_estimate_uses_the_shared_cjk_estimator():
    from odessy.context_budget.estimator import count_tokens
    for text in ('', 'plain english', 'código español', '中文测试内容',
                 '中文 and English', 'def f():\n    return "中文"', '，。！'):
        assert estimate_tokens(text) == count_tokens(text, chars_per_token=4)


def test_cjk_token_budget_tightens_effective_char_cap(tmp_path):
    store, _, cid, _, context = _make_context(tmp_path)
    assert estimate_tokens('中文测试内容') > estimate_tokens('abcdef')

    store.append(cid, event_id='t1:user', kind='user', payload={'text': '部署配置说明' * 40})
    store.append(cid, event_id='t1:assistant', kind='assistant', payload={'text': '服务端口配置' * 40})

    prepared = context.prepare(cid, query='检查端口配置', max_chars=24000, max_tokens=1000)
    used = context.get_used(cid)
    assert used['budget_chars'] < 3000
    assert len(prepared.turns) == 1


@pytest.mark.anyio
async def test_semantic_summary_method_recorded_and_timeout_safe(tmp_path):
    class _FakeModel:
        def complete(self, prompt):
            return '## Active goal\nShip PR 6\n## Verified facts\nCache stable\n## Decisions\nUse canonical order\n## Open questions\nNone'

    store, _, cid, _, context = _make_context(
        tmp_path, summarizer=build_model_summarizer(_FakeModel())
    )
    for i in range(1, 7):
        store.append(cid, event_id=f't{i}:user', kind='user', payload={'text': f'User {i}'})
        store.append(cid, event_id=f't{i}:assistant', kind='assistant', payload={'text': f'Assistant {i}'})

    row = await context.refresh_summary(cid, timeout_seconds=5.0)
    assert row is not None and row['method'] == SEMANTIC_METHOD

    context.prepare(cid, query='follow up')
    assert context.get_used(cid)['method'] == SEMANTIC_METHOD

    # A new checkpoint must call the slow summarizer rather than reuse the old row.
    for i in (7, 8, 9):
        store.append(cid, event_id=f't{i}:user', kind='user', payload={'text': f'User {i}'})
        store.append(cid, event_id=f't{i}:assistant', kind='assistant', payload={'text': f'Assistant {i}'})
    slow_context = ContextService(
        store,
        memory=MemoryService(store),
        retrieval=_EmptyRetrieval(),
        summarizer=lambda prompt: (time.sleep(0.5), 'late')[1],
    )
    fallback = await slow_context.refresh_summary(cid, timeout_seconds=0.1)
    assert fallback['method'] == METHOD
    await asyncio.sleep(0.6)
    assert slow_context.summarize(cid) == fallback
    # Ensure build_model_summarizer returns None when model lacks complete()
    assert build_model_summarizer(object()) is None

    store.close()
