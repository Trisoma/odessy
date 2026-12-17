"""Validation tests for checkpoint metadata parsing and hash-pool GC bounds."""
from __future__ import annotations

import json
import subprocess

import pytest
from test_checkpoint_service import Binding, Grants, Inspector, git

from odessy.application.checkpoints.service import (
    SCHEMA_VERSION,
    CheckpointError,
    CheckpointService,
)


def needs_git() -> bool:
    try:
        subprocess.run(['git', '--version'], capture_output=True, timeout=20, check=True)
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not needs_git(), reason='git is not installed')


def _make_service(tmp_path):
    root = tmp_path / 'workspace'
    root.mkdir()
    (root / 'a.txt').write_text('A\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', str(root)], check=True, timeout=60)
    git(root, 'config', 'user.email', 'fixture@example.test')
    git(root, 'config', 'user.name', 'Fixture')
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'init')
    binding = Binding(root)
    api = CheckpointService(
        inspector=Inspector(binding),
        request_grant=Grants(),
        state_dir=tmp_path / 'state',
    )
    return binding, api


@pytest.mark.parametrize('payload', ['[]', 'null', '"corrupt"', '123'])
def test_read_metadata_rejects_non_dict_json(tmp_path, payload: str) -> None:
    binding, api = _make_service(tmp_path)
    meta_path = api._metadata_path(binding)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(payload, encoding='utf-8')

    with pytest.raises(CheckpointError) as exc_info:
        api._read_metadata(binding)
    assert exc_info.value.status == 503


def test_read_metadata_rejects_bool_revision(tmp_path) -> None:
    binding, api = _make_service(tmp_path)
    meta_path = api._metadata_path(binding)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(
        json.dumps({'schema_version': SCHEMA_VERSION, 'revision': True, 'checkpoints': []}),
        encoding='utf-8',
    )

    with pytest.raises(CheckpointError) as exc_info:
        api._read_metadata(binding)
    assert exc_info.value.status == 503


def test_write_metadata_drops_out_of_bounds_and_non_int_hash_refs(tmp_path) -> None:
    binding, api = _make_service(tmp_path)
    meta_path = api._metadata_path(binding)
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    data = {
        'schema_version': SCHEMA_VERSION,
        'revision': 1,
        'hash_pool': ['a.txt\x00hash0', 'b.txt\x00hash1'],
        'checkpoints': [
            {
                'id': 'ckpt-1',
                'hash_refs': {
                    'a.txt': 0,
                    'neg.txt': -1,
                    'oob.txt': 99,
                    'bool.txt': False,
                    'bad.txt': ['unhashable'],
                },
            }
        ],
    }

    api._write_metadata(binding, data)
    saved = json.loads(meta_path.read_text('utf-8'))
    assert saved['hash_pool'] == ['a.txt\x00hash0']
    assert saved['checkpoints'][0]['hash_refs'] == {'a.txt': 0}
