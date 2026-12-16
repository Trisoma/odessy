"""Regression tests for WorkspaceInspector tree resilience, ReviewedWrite.capture, and recorded_outputs."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from odessy.application.workspace_inspector import (
    InspectorError,
    ReviewedWrite,
    WorkspaceBinding,
    WorkspaceInspector,
    recorded_outputs,
)
from odessy.authority.workspace_authority import WorkspaceAuthority
from odessy.runtime.types import PolicyDecision


class _FlakyEntryPolicy:
    """Allows directory listing and normal files, but raises PermissionError on one child."""

    def __init__(self, root) -> None:
        self.authority = WorkspaceAuthority(root)

    def identity(self):
        return ('policy', str(self.authority.workspace_root))

    def evaluate(self, request):
        path = request.arguments.get('path', '')
        if path == 'forbidden.txt':
            raise PermissionError('blocked by custom policy')
        return PolicyDecision('allow', 'test_allow', 'low')


@pytest.mark.asyncio
async def test_tree_skips_entry_when_policy_raises_permission_error(tmp_path):
    (tmp_path / 'visible.txt').write_text('ok', encoding='utf-8')
    (tmp_path / 'forbidden.txt').write_text('nope', encoding='utf-8')
    policy = _FlakyEntryPolicy(tmp_path)
    binding = WorkspaceBinding(
        service_instance_id='inst-1',
        session_id='s1',
        workspace_id='ws-1',
        label='demo',
        policy=policy,
        is_authorized=lambda: True,
        local=True,
    )
    inspector = WorkspaceInspector(lambda _sid: binding)

    result = await inspector.tree('s1', '.')
    names = [entry['name'] for entry in result['entries']]
    assert names == ['visible.txt']


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('request_id', 'arguments'),
    [
        ('req-1', None),
        ('req-1', ['path', 'content']),
        ('req-1', 'path'),
        (123, {'path': 'a.txt', 'content': 'hi'}),
        (True, {'path': 'a.txt', 'content': 'hi'}),
    ],
)
async def test_reviewed_write_capture_rejects_malformed_arguments_and_request_id(
    tmp_path, request_id, arguments
):
    policy = _FlakyEntryPolicy(tmp_path)
    binding = WorkspaceBinding(
        service_instance_id='inst-1',
        session_id='s1',
        workspace_id='ws-1',
        label='demo',
        policy=policy,
        is_authorized=lambda: True,
        local=True,
    )
    inspector = WorkspaceInspector(lambda _sid: binding)
    req = SimpleNamespace(name='filesystem.write', arguments=arguments)

    with pytest.raises(InspectorError) as exc_info:
        await ReviewedWrite.capture(inspector, 's1', request_id, req)
    assert exc_info.value.status == 400


def test_recorded_outputs_handles_none_and_malformed_observations():
    assert recorded_outputs({'tool_observations': None}, session_id='s1', turn_id='t1') == []
    assert recorded_outputs({'tool_observations': 123}, session_id='s1', turn_id='t1') == []
    assert recorded_outputs(SimpleNamespace(tool_observations=None), session_id='s1', turn_id='t1') == []

    mixed = {
        'tool_observations': [
            {'request': None, 'result': {'stdout': 'x', 'stderr': ''}},
            SimpleNamespace(request=None, result={'stdout': 'x', 'stderr': ''}, call_id='c0'),
            {
                'request': {'name': 'terminal.run'},
                'result': {'status': 'ok', 'stdout': 'hello', 'stderr': '', 'exit_code': 0},
                'call_id': 'c1',
            },
        ]
    }
    outputs = recorded_outputs(mixed, session_id='s1', turn_id='t1')
    assert len(outputs) == 1
    assert outputs[0]['call_id'] == 'c1'
    assert outputs[0]['stdout'] == 'hello'
