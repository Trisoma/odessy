"""Regression tests for RetrievalService ingest authorization, vector guards, and MAX_FILES."""
import asyncio
import hashlib
import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import Conflict, ConversationStore, Invalid
from odessy.application.retrieval.service import MAX_FILES, RetrievalService


def _setup(tmp_path, *, embeddings=None):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conv = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Retrieval',
    )
    files: dict[str, str] = {}

    async def read_file(cid, path):
        if path not in files:
            raise FileNotFoundError(path)
        text = files[path]
        return {'text': text, 'sha256': hashlib.sha256(text.encode()).hexdigest()}

    service = RetrievalService(
        store,
        project_workspace=lambda pid, sid, inst=None: 'ws-1',
        read_file=read_file,
        session_conversation=lambda sid: conv['id'],
        embeddings=embeddings,
    )
    return store, service, project['id'], conv['id'], files


def test_ingest_validates_project_id_and_session_id_via_authorize(tmp_path):
    _, service, project_id, _, files = _setup(tmp_path)
    files['notes.md'] = 'hello world\n'

    with pytest.raises(Invalid, match='project_id'):
        asyncio.run(service.ingest(
            'not-a-valid-project-id',
            session_id='sess-1',
            service_instance_id='inst-1',
            path='notes.md',
        ))

    with pytest.raises(Invalid, match='session_id'):
        asyncio.run(service.ingest(
            project_id,
            session_id='',
            service_instance_id='inst-1',
            path='notes.md',
        ))


def test_ingest_falls_back_to_keyword_when_embeddings_length_mismatches(tmp_path):
    class ShortEmbedder:
        model_id = 'test-embed'
        dims = 2
        check_assets = None
        check_ready = None

        def __call__(self, texts, query=False):
            # Intentionally return fewer vectors than chunks.
            return [[0.5, 0.5]]

    store, service, project_id, _, files = _setup(tmp_path, embeddings=ShortEmbedder())
    # Create content large enough to split into multiple chunks.
    files['multi.md'] = '\n'.join(f'line {i} alpha beta gamma' for i in range(1, 601))

    doc = asyncio.run(service.ingest(
        project_id,
        session_id='sess-1',
        service_instance_id='inst-1',
        path='multi.md',
    ))
    assert doc['status'] == 'ready'
    assert doc['chunks'] >= 2

    with store.connection() as db:
        vec_count = db.execute('SELECT COUNT(*) FROM retrieval_chunk_vectors').fetchone()[0]
    assert vec_count == 0


def test_ingest_allows_refreshing_existing_error_document_at_max_files(tmp_path):
    store, service, project_id, _, files = _setup(tmp_path)

    # Seed MAX_FILES documents in the project, with doc 0 in 'error' status.
    with store.connection() as db, db:
        for idx in range(MAX_FILES):
            status = 'error' if idx == 0 else 'ready'
            db.execute(
                'INSERT INTO retrieval_documents '
                '(id, project_id, path, revision, source_hash, status, chunks, error, size, '
                'verified_at, created_at, updated_at) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    uuid.uuid4().hex,
                    project_id,
                    f'doc_{idx}.md',
                    0,
                    '0' * 64,
                    status,
                    0,
                    'FileNotFoundError' if status == 'error' else None,
                    10,
                    None,
                    '2026-01-01T00:00:00Z',
                    '2026-01-01T00:00:00Z',
                ),
            )

    files['doc_0.md'] = 'recovered content\n'
    doc = asyncio.run(service.ingest(
        project_id,
        session_id='sess-1',
        service_instance_id='inst-1',
        path='doc_0.md',
    ))
    assert doc['status'] == 'ready'
    assert doc['revision'] == 1

    # Adding a brand-new 101st document must still be rejected with Conflict.
    files['extra.md'] = 'overflow\n'
    with pytest.raises(Conflict, match='maximum of 100'):
        asyncio.run(service.ingest(
            project_id,
            session_id='sess-1',
            service_instance_id='inst-1',
            path='extra.md',
        ))
