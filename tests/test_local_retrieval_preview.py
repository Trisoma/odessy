"""Preview composition, offline fallback, and inference-time drift."""
import asyncio
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from odessy.application.context.composition import build_wave2_services
from odessy.application.retrieval.embeddings import EmbeddingBackend
from odessy.application.retrieval.local_e5 import FILES, MODEL_DIR_ENV, REPOSITORY, REVISION

from test_retrieval_hybrid import BACKEND, vector_rows
from test_retrieval_service import ingest, setup


def test_documented_preview_downloads_match_pinned_assets():
    guide = Path(__file__).resolve().parents[1] / 'docs/ui/context-memory-retrieval.md'
    text = guide.read_text(encoding='utf-8')
    blocks = re.findall(r'^```powershell\n(.*?)^```[ \t]*$', text, re.M | re.S)
    setup, = [block for block in blocks if '.[test,ui,local-retrieval]' in block]
    lines = setup.splitlines()
    assert f"$revision = '{REVISION}'" in lines
    assert f'$base = "https://huggingface.co/{REPOSITORY}/resolve/$revision"' in lines
    download = re.compile(r'Invoke-WebRequest "\$base/(?P<remote>[^"]+)" '
                          r'-OutFile "\$modelDir/(?P<local>[^"]+)" -ErrorAction Stop')
    requests = [download.fullmatch(line) for line in lines if line.startswith('Invoke-WebRequest ')]
    assert all(requests)
    assert sorted(item['local'] for item in requests) == sorted(FILES)
    assert all(item['remote'].split('/')[-1] == item['local'] for item in requests)
    assert f'$env:{MODEL_DIR_ENV} = $modelDir.FullName' in lines
    assert f'Remove-Item Env:{MODEL_DIR_ENV} -ErrorAction SilentlyContinue' in text


@pytest.mark.parametrize('status', ('keyword', 'model_missing', 'model_failed'))
def test_desktop_composition_keeps_keyword_search(tmp_path, monkeypatch, status):
    if status == 'keyword':
        monkeypatch.delenv(MODEL_DIR_ENV, raising=False)
    else:
        model = tmp_path / 'model'
        model.mkdir()
        monkeypatch.setenv(MODEL_DIR_ENV, str(model))
        if status == 'model_failed':
            for asset in FILES:
                (model / asset).write_bytes(b'corrupt')
    store, project, conversation, workspace, _ = setup(tmp_path, {
        'notes.py': 'def authorize_batch(calls):\n    return all(calls)\n',
    })
    try:
        wave = build_wave2_services(
            store=store, resolve_conversation_owner=None, resolve_context_workspace=None,
            resolve_project_workspace=workspace.project_workspace,
            read_context_file=workspace.read_file,
            session_conversation=lambda _: conversation['id'],
        )
        assert (wave.retrieval.embeddings is None) == (status == 'keyword')
        app = FastAPI()
        wave.registrars[-1](app, None)
        root = f'/v1/projects/{project["id"]}'
        with TestClient(app) as client:
            indexed = client.post(f'{root}/documents', json={
                'session_id': 's1', 'service_instance_id': 'svc', 'path': 'notes.py',
            })
            assert indexed.status_code == 201
            assert indexed.json()['status'] == 'ready'
            result = client.get(f'{root}/retrieve', params={
                'session_id': 's1', 'query': 'authorize_batch',
            }).json()
        assert result['search_status'] == status
        citation, = result['citations']
        assert (citation['path'], citation['start_line'], citation['end_line']) == ('notes.py', 1, 2)
        assert vector_rows(store) == []
    finally:
        store.close()


def test_failed_query_preserves_keyword_citations_and_failed_refresh_removes_vectors(tmp_path):
    store, project, _, workspace, service = setup(tmp_path, {'notes.md': 'A credential expires.'})
    project_id = project['id']
    try:
        service.embeddings = BACKEND
        old = ingest(service, project_id, 'notes.md')
        assert vector_rows(store)

        def fail(_):
            raise RuntimeError('local inference failed')

        service.embeddings = EmbeddingBackend(BACKEND.model_id, BACKEND.dims, fail)
        result = asyncio.run(service.search(project_id, 'credential', session_id='s1'))
        assert result['search_status'] == 'model_failed'
        assert [c['text'] for c in result['citations']] == ['A credential expires.']

        workspace.files['notes.md'] = 'A credential may be renewed.'
        new = ingest(service, project_id, 'notes.md')
        assert old['id'] == new['id'] and old['source_hash'] != new['source_hash']
        assert vector_rows(store) == []
        service.embeddings = BACKEND
        assert service.retrieve(project_id, 'token')['citations'] == []
        ingest(service, project_id, 'notes.md')
        assert service.retrieve(project_id, 'token')['citations'][0]['text'] == workspace.files['notes.md']
        service.delete(project_id, new['id'], expected_revision=new['revision'] + 1)
        assert vector_rows(store) == []
        assert service.retrieve(project_id, 'token')['citations'] == []
    finally:
        store.close()


def test_query_checks_sources_again_after_inference(tmp_path):
    store, project, _, workspace, service = setup(tmp_path, {'notes.md': 'A credential expires.'})
    project_id = project['id']

    def edit_on_query(texts):
        workspace.files['notes.md'] = 'Source changed while the model was running.'
        return BACKEND(texts)

    try:
        service.embeddings = EmbeddingBackend(BACKEND.model_id, BACKEND.dims, BACKEND.embed,
                                              embed_query=edit_on_query)
        document = ingest(service, project_id, 'notes.md')
        result = asyncio.run(service.search(project_id, 'token', session_id='s1'))
        assert result['citations'] == []
        assert result['stale_document_ids'] == [document['id']]
    finally:
        store.close()
