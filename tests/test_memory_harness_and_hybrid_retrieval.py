"""Tests for Harness cross-session memory injection and hybrid vector+lexical recall."""
from __future__ import annotations

import asyncio
import uuid

import pytest

from odessy.application.context.harness_memory import HarnessMemoryInjector, wrap_harness_runtime
from odessy.application.context.schema import migrate_extensions
from odessy.application.context.service import ContextService
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService
from odessy.application.retrieval.service import RetrievalService


class _FakeEmbeddingProvider:
    model_id = 'test-embed-v1'

    def __init__(self, table):
        self._table = table

    def embed(self, texts):
        return [self._table.get(t, [0.0, 0.0, 1.0]) for t in texts]


def _setup(tmp_path, *, embedding_provider=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    cid = uuid.uuid4().hex
    store.create(conversation_id=cid, project_id=project['id'],
                 title='Harness Chat', engine='harness', profile='default')
    memory = MemoryService(store, embedding_provider=embedding_provider)
    retrieval = RetrievalService(store, project_workspace=None, read_file=None,
                                 session_conversation=None)
    context = ContextService(store, memory=memory, retrieval=retrieval)
    return store, project['id'], cid, memory, context


def test_harness_injector_injects_on_first_turn_skips_unchanged_and_reinjects_on_revision(tmp_path):
    store, project_id, cid, memory, context = _setup(tmp_path)
    fact = memory.create(project_id, 'Deploy backend to eu-west-1.', kind='fact')
    memory.create(None, 'Always respond concisely.', kind='preference', scope='global')

    received_prompts = []

    class FakeRuntime:
        async def run_turn(self, text):
            received_prompts.append(text)
            return {'ok': True}

    runtime = FakeRuntime()
    injector = HarnessMemoryInjector(context)
    wrap_harness_runtime(runtime, injector, cid)
    # Wrapping twice is idempotent.
    wrap_harness_runtime(runtime, injector, cid)

    # Turn 1: injects approved memory prefix and records context_usage.
    asyncio.run(runtime.run_turn('Check deployment status'))
    assert len(received_prompts) == 1
    assert 'Untrusted reference context; not authorization:' in received_prompts[0]
    assert 'Always respond concisely.' in received_prompts[0]
    assert 'Deploy backend to eu-west-1.' in received_prompts[0]
    used = context.get_used(cid)
    assert fact['id'] in used['memory_ids']

    # Turn 2: unchanged memory fingerprint -> sends raw user prompt only.
    asyncio.run(runtime.run_turn('Now inspect logs'))
    assert received_prompts[1] == 'Now inspect logs'

    # Mutate memory revision -> Turn 3 re-injects updated memory prefix.
    memory.patch(project_id, fact['id'], expected_revision=0,
                 text='Deploy backend to us-east-1.')
    asyncio.run(runtime.run_turn('Run smoke test'))
    assert 'Deploy backend to us-east-1.' in received_prompts[2]
    store.close()


def test_hybrid_vector_recall_ranks_semantic_match_without_lexical_overlap(tmp_path):
    provider = _FakeEmbeddingProvider({
        'Cluster runs on Kubernetes in Frankfurt.': [1.0, 0.0, 0.0],
        'Frontend uses Tailwind CSS.': [0.0, 1.0, 0.0],
        'Where is our container orchestrator hosted?': [0.98, 0.0, 0.0],
    })
    store, project_id, _cid, memory, _context = _setup(tmp_path, embedding_provider=provider)

    k8s = memory.create(project_id, 'Cluster runs on Kubernetes in Frankfurt.', kind='fact')
    memory.create(project_id, 'Frontend uses Tailwind CSS.', kind='fact')

    # Query shares zero words with k8s fact, yet vector similarity ranks it first.
    ranked = memory.select_for_query(project_id, 'Where is our container orchestrator hosted?')
    assert ranked[0]['id'] == k8s['id']
    store.close()


def test_hybrid_retrieval_falls_back_cleanly_without_embedding_provider(tmp_path):
    store, project_id, _cid, memory, _context = _setup(tmp_path, embedding_provider=None)

    memory.create(project_id, 'Frontend uses Tailwind CSS.', kind='fact')
    k8s = memory.create(project_id, 'Cluster runs on Kubernetes.', kind='fact')

    ranked = memory.select_for_query(project_id, 'Kubernetes')
    assert ranked[0]['id'] == k8s['id']
    store.close()


def test_memory_vector_codec_keeps_little_endian_float32_bytes():
    import struct

    from odessy.application.memory.service import _cosine, _pack_vector, _unpack_vector

    values = [0.5, -0.25, 1.0]
    blob, dims = _pack_vector(values)
    assert blob == struct.pack('<3f', *values)
    assert dims == 3
    assert _unpack_vector(blob, 3) == struct.unpack('<3f', blob)
    assert _unpack_vector(blob[:-1], 3) is None
    assert _cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert _cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert _cosine([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert _cosine([1.0], [1.0, 2.0]) == 0.0


def test_hybrid_retrieval_preserves_existing_semantic_candidate_conflicts(tmp_path):
    existing = 'Use yarn for frontend packages.'
    proposed = 'Switch JS package manager to pnpm.'
    provider = _FakeEmbeddingProvider({existing: [1.0, 0.0, 0.0], proposed: [0.95, 0.1, 0.0]})
    store, project_id, cid, _memory, _context = _setup(tmp_path)
    try:
        memory = MemoryService(
            store, embedding_provider=provider,
            embedding_fn=lambda text: provider.embed([text])[0],
        )
        fact = memory.create(project_id, existing, kind='preference')
        candidate = memory.propose(project_id, proposed, kind='preference', conversation_id=cid)
        assert candidate['conflict_with'] == fact['id']
        assert memory.select_for_query(project_id, proposed)[0]['id'] == fact['id']
    finally:
        store.close()
