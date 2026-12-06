"""End-to-end tests for previewing and safely applying delegated worktree patches."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from odessy.collaboration.patch_apply import (
    PatchApplyError,
    apply_worktree_patch,
    preview_worktree_patch,
)

needs_git = pytest.mark.skipif(shutil.which('git') is None, reason='git required')


def _make_repo_and_worktree(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init'], cwd=repo, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=repo, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=repo, check=True)
    (repo / 'app.py').write_text('x = 1\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'app.py'], cwd=repo, check=True)
    subprocess.run(['git', 'commit', '-m', 'init'], cwd=repo, check=True, capture_output=True)

    wt = tmp_path / 'wt'
    subprocess.run(['git', 'worktree', 'add', '--detach', str(wt), 'HEAD'], cwd=repo, check=True, capture_output=True)
    return repo, wt


@needs_git
def test_preview_and_apply_worktree_patch_with_safety_snapshot(tmp_path):
    repo, wt = _make_repo_and_worktree(tmp_path)
    (wt / 'app.py').write_text('x = 2\n', encoding='utf-8')
    (wt / 'created.py').write_text('y = 3\n', encoding='utf-8')

    preview = preview_worktree_patch(repo, wt)
    assert preview['conflict_free'] is True
    assert preview['changed_files'] == ['app.py', 'created.py']

    # Unapproved apply must be refused
    with pytest.raises(PermissionError):
        apply_worktree_patch(repo, wt, expected_sha256=preview['patch_sha256'], approved=False)

    # Stale hash must be refused
    with pytest.raises(PatchApplyError, match='changed since preview'):
        apply_worktree_patch(repo, wt, expected_sha256='0' * 64, approved=True)

    # Approved apply takes pre-apply safety snapshot and applies both edited & new files
    receipt = apply_worktree_patch(
        repo,
        wt,
        expected_sha256=preview['patch_sha256'],
        approved=True,
        pre_apply_snapshot=lambda: {'id': 'ckpt_' + 'a' * 32},
    )
    assert receipt['status'] == 'applied'
    assert receipt['safety_checkpoint_id'] == 'ckpt_' + 'a' * 32
    assert (repo / 'app.py').read_text(encoding='utf-8') == 'x = 2\n'
    assert (repo / 'created.py').read_text(encoding='utf-8') == 'y = 3\n'
