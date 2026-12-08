"""Preview and safely apply a delegated worktree's patch back to the main workspace.

Every apply requires:
1. A prior preview whose ``patch_sha256`` still matches the worktree diff;
2. Clean ``git apply --check`` against the target repository;
3. Optional policy/hook review of every changed file;
4. Explicit approval (``approved=True``);
5. Optional pre-apply safety snapshot via ``CheckpointService`` so the user can
   undo the applied patch (including newly created files) in one step.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Callable, Mapping

GIT_TIMEOUT = 60
MAX_PATCH_BYTES = 2 * 1024 * 1024


class PatchApplyError(RuntimeError):
    """Raised when a delegated patch cannot be previewed or safely applied."""


def _git(cwd: Path, *args: str, input_bytes: bytes | None = None,
         env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    environment = dict(os.environ)
    environment.update({'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0', 'LC_ALL': 'C'})
    if env:
        environment.update(env)
    return subprocess.run(
        ['git', '-c', 'core.fsmonitor=false', '-C', str(cwd), *args],
        input=input_bytes,
        stdin=None if input_bytes is not None else subprocess.DEVNULL,
        capture_output=True,
        timeout=GIT_TIMEOUT,
        env=environment,
        check=False,
    )


def _extract_worktree_patch(worktree_path: Path) -> tuple[bytes, list[str]]:
    """Build a unified Git patch covering tracked edits and untracked new files."""
    if not worktree_path.is_dir():
        raise PatchApplyError('Delegated worktree does not exist')
    handle, index_path = tempfile.mkstemp(prefix='.odessy-patch-idx-')
    os.close(handle)
    index = Path(index_path)
    try:
        env = {'GIT_INDEX_FILE': str(index)}
        head = _git(worktree_path, 'read-tree', 'HEAD', env=env)
        if head.returncode != 0:
            raise PatchApplyError('Failed to read worktree HEAD into temporary index')
        add = _git(worktree_path, 'add', '-A', env=env)
        if add.returncode != 0:
            raise PatchApplyError('Failed to collect worktree changes')
        names = _git(worktree_path, 'diff', '--cached', '--name-only', '-z', env=env)
        if names.returncode != 0:
            raise PatchApplyError('Failed to list worktree changed files')
        changed_files = sorted(
            item.decode('utf-8', errors='replace')
            for item in names.stdout.split(b'\x00')
            if item
        )
        diff = _git(worktree_path, 'diff', '--cached', '--binary', env=env)
        if diff.returncode != 0:
            raise PatchApplyError('Failed to generate worktree patch')
        if len(diff.stdout) > MAX_PATCH_BYTES:
            raise PatchApplyError('Delegated patch exceeds the 2 MiB safety limit')
        return diff.stdout, changed_files
    finally:
        index.unlink(missing_ok=True)


def preview_worktree_patch(
    repo_root: Path,
    worktree_path: Path,
    *,
    review_fn: Callable[[list[str]], list[Any]] | None = None,
) -> dict[str, Any]:
    """Inspect a delegated worktree patch against ``repo_root`` without mutating anything."""
    repo_root = Path(repo_root).resolve()
    worktree_path = Path(worktree_path).resolve()
    patch_bytes, changed_files = _extract_worktree_patch(worktree_path)
    patch_sha256 = hashlib.sha256(patch_bytes).hexdigest()
    review_issues = list(review_fn(changed_files)) if callable(review_fn) else []
    if not patch_bytes:
        return {
            'patch_sha256': patch_sha256,
            'changed_files': changed_files,
            'patch_bytes': 0,
            'conflict_free': True,
            'check_error': '',
            'review_issues': review_issues,
        }
    check = _git(repo_root, 'apply', '--check', '--whitespace=nowarn', '-', input_bytes=patch_bytes)
    return {
        'patch_sha256': patch_sha256,
        'changed_files': changed_files,
        'patch_bytes': len(patch_bytes),
        'conflict_free': check.returncode == 0,
        'check_error': check.stderr.decode('utf-8', errors='replace').strip() if check.returncode != 0 else '',
        'review_issues': review_issues,
    }


def apply_worktree_patch(
    repo_root: Path,
    worktree_path: Path,
    *,
    expected_sha256: str,
    approved: bool = False,
    pre_apply_snapshot: Callable[[], Mapping[str, Any] | str | None] | None = None,
    review_fn: Callable[[list[str]], list[Any]] | None = None,
) -> dict[str, Any]:
    """Apply an approved, hash-verified worktree patch to ``repo_root`` with a safety snapshot."""
    if approved is not True:
        raise PermissionError('Applying a delegated patch requires explicit approval')
    repo_root = Path(repo_root).resolve()
    worktree_path = Path(worktree_path).resolve()
    patch_bytes, changed_files = _extract_worktree_patch(worktree_path)
    patch_sha256 = hashlib.sha256(patch_bytes).hexdigest()
    if patch_sha256 != expected_sha256:
        raise PatchApplyError('Delegated patch changed since preview; preview again before applying')
    if callable(review_fn):
        issues = list(review_fn(changed_files))
        if issues:
            raise PatchApplyError(f'Delegated patch blocked by policy review: {issues[0]}')
    if not patch_bytes:
        return {
            'status': 'no_changes',
            'patch_sha256': patch_sha256,
            'changed_files': [],
            'safety_checkpoint_id': None,
        }
    check = _git(repo_root, 'apply', '--check', '--whitespace=nowarn', '-', input_bytes=patch_bytes)
    if check.returncode != 0:
        detail = check.stderr.decode('utf-8', errors='replace').strip()
        raise PatchApplyError(f'Delegated patch does not apply cleanly: {detail}')

    safety_id = None
    if callable(pre_apply_snapshot):
        snap = pre_apply_snapshot()
        if isinstance(snap, Mapping):
            safety_id = snap.get('id')
        elif isinstance(snap, str):
            safety_id = snap

    applied = _git(repo_root, 'apply', '--whitespace=nowarn', '-', input_bytes=patch_bytes)
    if applied.returncode != 0:
        detail = applied.stderr.decode('utf-8', errors='replace').strip()
        raise PatchApplyError(f'Failed to apply delegated patch: {detail}')
    return {
        'status': 'applied',
        'patch_sha256': patch_sha256,
        'changed_files': changed_files,
        'safety_checkpoint_id': safety_id,
    }
