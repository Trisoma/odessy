"""Hybrid retrieval: vectors fill a wording gap, fusion keeps keywords in charge.

The fake backend is deliberately semantic in one dimension only: it maps a handful of
synonyms onto the same axis, which is enough to prove that a document using different
words can still be found, without downloading anything.
"""
import asyncio
import re
import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.retrieval import embeddings as embeddings_mod
from odessy.application.retrieval.embeddings import (EmbeddingBackend, dot, pack, rrf,
                                                    unpack)
from odessy.application.retrieval.service import RetrievalService

from test_retrieval_service import FakeWorkspace

DIMS = 8
TOPICS = {'token': 0, 'credential': 0, 'auth': 0,
          'cache': 1, 'cached': 1, 'prefix': 1,
          'summary': 2, 'checkpoint': 2, 'frozen': 2}


def embed(texts):
    vectors = []
    for text in texts:
        vector = [0.0] * DIMS
        for word in re.findall(r'[a-z]+', text.casefold()):
            slot = TOPICS.get(word)
            if slot is not None:
                vector[slot] += 1.0
        if not any(vector):
            vector[DIMS - 1] = 0.01  # never a zero vector, so nothing divides by zero
        vectors.append(vector)
    return vectors


BACKEND = EmbeddingBackend(model_id='fake-v1', dims=DIMS, embed=embed)
OTHER = EmbeddingBackend(model_id='other-v1', dims=DIMS, embed=embed)

#: No word here appears in the question below; only the synonym axis connects them.
CREDENTIALS = 'The credential is verified before a tool runs.\n'


def setup(tmp_path, files, backend=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conversation = store.create(conversation_id=uuid.uuid4().hex, project_id=project['id'],
                                engine='legacy', profile='default', title='Chat')
    workspace = FakeWorkspace(files)
    service = RetrievalService(store, project_workspace=workspace.project_workspace,
                               read_file=workspace.read_file,
                               session_conversation=lambda sid: conversation['id'],
                               embeddings=backend)
    for path in files:
        asyncio.run(service.ingest(project['id'], session_id='s1',
                                   service_instance_id='svc', path=path))
    return store, project, service


def vector_rows(store):
    with store.connection() as db:
        return db.execute('SELECT * FROM retrieval_chunk_vectors').fetchall()


def test_no_backend_writes_no_vectors_and_keeps_keyword_retrieval(tmp_path):
    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS})

    assert vector_rows(store) == []
    assert service.retrieve(project['id'], 'token validation')['citations'] == []
    store.close()


def test_backend_indexes_every_chunk_once(tmp_path):
    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)

    rows = vector_rows(store)
    with store.connection() as db:
        chunks = db.execute('SELECT COUNT(*) FROM retrieval_chunks').fetchone()[0]
    assert len(rows) == chunks == 1
    assert rows[0]['model_id'] == 'fake-v1' and rows[0]['dims'] == DIMS
    assert unpack(rows[0]['vector'], DIMS)
    store.close()


def test_a_document_using_different_words_is_found_through_vectors(tmp_path):
    """The question says "token", the document says "credential": no shared term."""

    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)

    citations = service.retrieve(project['id'], 'token validation')['citations']

    assert [citation['path'] for citation in citations] == ['notes.md']
    store.close()


def test_another_models_vectors_are_never_compared(tmp_path):
    """Vectors only mean something next to the model that produced them."""

    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)
    other = RetrievalService(store, project_workspace=service.project_workspace,
                             read_file=service.read_file,
                             session_conversation=service.session_conversation,
                             embeddings=OTHER)

    # Indexed by fake-v1, asked by other-v1: the vectors are invisible, so only the
    # keyword tier runs and the synonym match is gone.
    assert other.retrieve(project['id'], 'token validation')['citations'] == []
    store.close()


def test_refresh_replaces_vectors_instead_of_stacking_them(tmp_path):
    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)
    asyncio.run(service.ingest(project['id'], session_id='s1',
                               service_instance_id='svc', path='notes.md'))

    with store.connection() as db:
        chunks = db.execute('SELECT COUNT(*) FROM retrieval_chunks').fetchone()[0]
    assert len(vector_rows(store)) == chunks == 1
    store.close()


def test_rrf_prefers_the_chunk_both_rankings_agree_on():
    keyword = [({'id': 'a'}, 1.0), ({'id': 'b'}, 0.5)]
    vector = [({'id': 'b'}, 0.9), ({'id': 'c'}, 0.8)]

    fused = RetrievalService._fuse(keyword, vector, 3)

    # 'b' is second and first; 'a' and 'c' are each first in one order only.
    assert [row['id'] for row, _score in fused][0] == 'b'
    assert {row['id'] for row, _score in fused} == {'a', 'b', 'c'}


def test_fusion_scores_drop_as_the_rank_grows():
    fused = dict(rrf([['first', 'second', 'third']]))
    assert fused['first'] > fused['second'] > fused['third']


def test_dot_without_numpy_is_a_plain_loop(monkeypatch):
    monkeypatch.setattr(embeddings_mod, '_numpy', None)
    assert dot([1.0, 0.0], [[1.0, 0.0], [0.0, 1.0]]) == pytest.approx([1.0, 0.0])


def test_dot_with_numpy_matches_the_plain_loop(monkeypatch):
    query, vectors = [0.3, -0.2, 0.9], [[0.1, 0.2, 0.3], [1.0, 0.0, -1.0]]
    monkeypatch.setattr(embeddings_mod, '_numpy', None)
    expected = dot(query, vectors)
    monkeypatch.setattr(embeddings_mod, '_numpy', pytest.importorskip('numpy'))
    assert dot(query, vectors) == pytest.approx(expected)


def test_vectors_round_trip_and_reject_a_wrong_width():
    blob = pack([0.5, -0.25, 1.0])
    assert unpack(blob, 3) == pytest.approx([0.5, -0.25, 1.0])
    assert unpack(blob, 4) == []


def test_backend_normalises_and_rejects_a_wrong_width():
    values = BACKEND(['token token'])
    assert sum(value * value for value in values[0]) == pytest.approx(1.0)
    broken = EmbeddingBackend(model_id='bad', dims=4, embed=lambda texts: [[1.0, 2.0]])
    with pytest.raises(ValueError, match='dimensions'):
        broken(['x'])


def test_keyword_and_vector_agreeing_ranks_the_chunk_first(tmp_path):
    """A chunk that both rankers like must beat one only the vectors like."""

    files = {'a.md': 'The credential is verified before a tool runs.\n',
             'b.md': 'Unrelated notes about token handling and credentials.\n'}
    store, project, service = setup(tmp_path, files, BACKEND)

    citations = service.retrieve(project['id'], 'token', limit=2)['citations']

    assert citations[0]['path'] == 'b.md'  # the only keyword hit, also a vector hit
    store.close()


def test_stale_documents_contribute_no_vectors(tmp_path):
    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)
    with store.connection() as db:
        db.execute("UPDATE retrieval_documents SET status = 'stale'")
        db.commit()

    assert service.retrieve(project['id'], 'token')['citations'] == []
    store.close()


@pytest.mark.parametrize('vectors', [[], [[1.0, 0.0], [0.0, 1.0]]])
def test_backend_requires_one_vector_per_input(vectors):
    backend = EmbeddingBackend(model_id='bad-count', dims=2, embed=lambda texts: vectors)
    with pytest.raises(ValueError, match='vector.*count|count.*vector'):
        backend(['one input'])


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])
def test_backend_rejects_nonfinite_coordinates(value):
    backend = EmbeddingBackend(model_id='nonfinite', dims=2,
                               embed=lambda texts: [[value, 1.0]])
    with pytest.raises(ValueError, match='finite'):
        backend(['one input'])


def test_same_model_with_different_width_keeps_keyword_behavior(tmp_path):
    store, project, service = setup(tmp_path, {'notes.md': CREDENTIALS}, BACKEND)
    service.embeddings = None
    expected = service.retrieve(project['id'], 'credential')
    service.embeddings = EmbeddingBackend(model_id=BACKEND.model_id, dims=2,
                                         embed=lambda texts: [[1.0, 0.0] for _ in texts])
    assert service.retrieve(project['id'], 'credential') == {**expected, 'search_status': 'refresh_required'}
    store.close()


def test_hybrid_keeps_searching_tiers_below_candidate_pool(tmp_path, monkeypatch):
    store, project, service = setup(tmp_path, {'only.md': 'alpha ' * 10}, BACKEND)
    calls = []
    original = service._substring_rows

    def tracking(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(service, '_substring_rows', tracking)
    result = service.retrieve(project['id'], 'alpha', limit=1)
    assert calls == [True]
    assert result['citations']
    store.close()


def test_vector_ceiling_falls_back_to_keywords_without_embedding_query(tmp_path, monkeypatch):
    store, project, service = setup(tmp_path, {'a.md': CREDENTIALS,
                                              'b.md': 'credential notes'}, BACKEND)
    service.embeddings = None
    expected = service.retrieve(project['id'], 'credential')
    def forbidden(texts):
        raise AssertionError('over-limit query must not call the backend')
    service.embeddings = EmbeddingBackend(model_id=BACKEND.model_id, dims=DIMS, embed=forbidden)
    monkeypatch.setattr('odessy.application.retrieval.service.MAX_VECTORS', 1)
    assert service.retrieve(project['id'], 'credential') == {**expected, 'search_status': 'vector_limit'}
    store.close()
