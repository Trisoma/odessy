"""Tests for opt-in deletion of newly created files on checkpoint restore."""
from __future__ import annotations

import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from odessy.application.checkpoints.service import CheckpointService
from odessy.authority.policy import OdessyPolicy

needs_git = pytest.mark.skipif(shutil.which('git') is None, reason='git required')
needs_restore = pytest.mark.skipif(os.name == 'nt', reason='POSIX dir_fd unlink test')


def _workspace(tmp_path):
    root = tmp_path / 'workspace'
    root.mkdir()
    subprocess.run(['git', 'init'], cwd=root, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=root, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=root, check=True)
    (root / 'readme.txt').write_text('Before\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'readme.txt'], cwd=root, check=True)
    subprocess.run(['git', 'commit', '-m', 'init'], cwd=root, check=True, capture_output=True)
    policy = OdessyPolicy(root)
    info = root.resolve().stat()
    binding = SimpleNamespace(
        root_path=root,
        workspace_id='ws1',
        local=True,
        policy=policy,
        root_identity=(info.st_dev, info.st_ino),
        is_authorized=lambda: True,
        identity=lambda: ('ws1', info.st_dev, info.st_ino),
    )
    return root, binding


def _service(tmp_path, binding):
    inspector = SimpleNamespace(binding=lambda sid: binding)
    return CheckpointService(
        inspector=inspector,
        request_grant=lambda sid, plan: True,
        state_dir=tmp_path / 'state',
    )


@needs_git
@needs_restore
def test_restore_delete_created_removes_new_files_and_safety_restores_them(tmp_path):
    root, binding = _workspace(tmp_path)
    api = _service(tmp_path, binding)
    baseline = api.create('s1', 'baseline')

    # Modify existing file and create a new file
    (root / 'readme.txt').write_text('After\n', encoding='utf-8')
    (root / 'generated.py').write_text('print("new")\n', encoding='utf-8')

    # Default preview/restore keeps created files
    default_preview = api.preview('s1', baseline['id'])
    assert all(c['path'] != 'generated.py' for c in default_preview['changes'])

    # Opt-in delete_created=True flags created file and removes it safely
    preview = api.preview('s1', baseline['id'], delete_created=True)
    changes = {c['path']: c['status'] for c in preview['changes']}
    assert changes['readme.txt'] == 'modified'
    assert changes['generated.py'] == 'created'

    receipt = api.restore(
        's1',
        baseline['id'],
        preview_hash=preview['preview_hash'],
        expected_revision=preview['expected_revision'],
        delete_created=True,
    )
    assert (root / 'readme.txt').read_text(encoding='utf-8') == 'Before\n'
    assert not (root / 'generated.py').exists()

    # Safety checkpoint captured the created file so it can be restored (redo)
    safety_id = receipt['safety_checkpoint_id']
    redo_preview = api.preview('s1', safety_id)
    api.restore(
        's1',
        safety_id,
        preview_hash=redo_preview['preview_hash'],
        expected_revision=redo_preview['expected_revision'],
    )
    assert (root / 'readme.txt').read_text(encoding='utf-8') == 'After\n'
    assert (root / 'generated.py').read_text(encoding='utf-8') == 'print("new")\n'
