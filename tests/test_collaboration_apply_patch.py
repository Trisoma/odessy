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


def test_patch_apply_contract_requires_preview_hash_and_human_confirmation(tmp_path):
    from types import SimpleNamespace

    from odessy.authority.policy import OdessyPolicy
    from odessy.collaboration.context import collaboration_scope
    from odessy.runtime.types import ToolRequest
    from odessy.tools.tool_contracts import validate_tool_arguments

    arguments = {"job_id": "job-1", "expected_sha256": "a" * 64}
    validate_tool_arguments("agent.apply_patch", arguments)
    with pytest.raises(ValueError, match="expected_sha256"):
        validate_tool_arguments("agent.apply_patch", {"job_id": "job-1"})
    with pytest.raises(ValueError, match="approval"):
        validate_tool_arguments("agent.apply_patch", {**arguments, "approval": "forged"})
    service = SimpleNamespace(config=SimpleNamespace(
        settings=SimpleNamespace(enabled=True, automatic=True, default_participant="peer"),
        participants={},
    ))
    request = ToolRequest("agent.apply_patch", arguments)
    policy = OdessyPolicy(workspace_root=tmp_path)
    assert policy.evaluate(request).action == "deny"
    with collaboration_scope(service):
        assert policy.evaluate(request).requires_confirmation


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.mark.anyio
async def test_apply_patch_tool_redeems_one_human_grant_before_dispatch():
    from types import SimpleNamespace

    from mcp import Client

    from odessy.collaboration.context import ApprovalGrants
    from odessy.collaboration.tools import build_collaboration_server

    calls = []

    def apply(job_id, *, expected_sha256, approved):
        calls.append((job_id, expected_sha256, approved))
        return {'status': 'applied'}

    grants = ApprovalGrants()
    server = build_collaboration_server(
        SimpleNamespace(), jobs=object(), grants=grants, patch_applier=apply,
    )
    arguments = {'job_id': 'job-1', 'expected_sha256': 'a' * 64}
    async with Client(server) as client:
        denied = await client.call_tool('agent.apply_patch', arguments)
        assert denied.is_error
        assert calls == []
        token = grants.issue('agent.apply_patch')
        applied = await client.call_tool('agent.apply_patch', {**arguments, 'approval': token})
        assert not applied.is_error
        denied = await client.call_tool('agent.apply_patch', {**arguments, 'approval': token})
        assert denied.is_error
    assert calls == [('job-1', 'a' * 64, True)]
