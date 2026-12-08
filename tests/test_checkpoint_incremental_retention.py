"""Tests for tiered checkpoint retention (protecting task-start) and stat-cached auto_snapshot."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from odessy.application.checkpoints.service import RETENTION, CheckpointService
from odessy.authority.policy import OdessyPolicy

needs_git = pytest.mark.skipif(shutil.which('git') is None, reason='git required')


def _workspace(tmp_path):
    root = tmp_path / 'workspace'
    root.mkdir()
    subprocess.run(['git', 'init'], cwd=root, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=root, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=root, check=True)
    (root / 'work.txt').write_text('v0\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'work.txt'], cwd=root, check=True)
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
def test_task_start_snapshot_survives_long_multi_step_pruning(tmp_path):
    root, binding = _workspace(tmp_path)
    api = _service(tmp_path, binding)

    task_start = api.auto_snapshot('s1', 'task start')
    assert task_start is not None
    task_start_id = task_start['id']

    # Exceed RETENTION with intermediate step snapshots
    for i in range(1, RETENTION + 6):
        (root / 'work.txt').write_text(f'v{i}\n', encoding='utf-8')
        snap = api.auto_snapshot('s1', f'step {i}')
        assert snap is not None

    remaining_ids = {item['id'] for item in api.list('s1')['checkpoints']}
    assert len(remaining_ids) == RETENTION
    assert task_start_id in remaining_ids


@needs_git
def test_auto_snapshot_stat_cache_avoids_rereading_unchanged_files(tmp_path, monkeypatch):
    root, binding = _workspace(tmp_path)
    api = _service(tmp_path, binding)

    first = api.auto_snapshot('s1', 'task start')
    assert first is not None and first['deduplicated'] is False

    # Count Path.read_bytes calls on the workspace file during a no-op auto_snapshot
    reads = []
    real_read_bytes = Path.read_bytes

    def counting_read_bytes(self):
        if self.name == 'work.txt':
            reads.append(self)
        return real_read_bytes(self)

    monkeypatch.setattr(Path, 'read_bytes', counting_read_bytes)

    second = api.auto_snapshot('s1', 'step 1')
    assert second is not None
    assert second['deduplicated'] is True
    assert second['id'] == first['id']
    assert reads == []
