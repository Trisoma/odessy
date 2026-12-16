"""Regression tests for resetting execution_access credentials when executor.run() exits."""
from __future__ import annotations

import asyncio

import pytest

from odessy.application import execution_access, executor


def test_executor_run_resets_execution_access_on_exit(tmp_path, monkeypatch):
    issued: list[str] = []

    class _FailingNodeServer:
        def __init__(self, workspace, *, host, extra_env):
            self.secret = extra_env['ODESSY_MCP_TOKEN']

        async def __aenter__(self):
            # Credential is configured while the server starts.
            token = execution_access.issue('pairing-1', str(tmp_path))
            assert token == self.secret
            assert execution_access.validate(token, workspace=str(tmp_path))
            issued.append(token)
            raise RuntimeError('simulated server failure')

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(executor, 'lan_interfaces', lambda: [('192.168.1.10', '192.168.1.0/24')])
    monkeypatch.setattr(executor, 'NodeToolServerHttp', _FailingNodeServer)

    settings = executor.HostSettings(device_id='dev-1', name='host-1', workspace=tmp_path)

    with pytest.raises(RuntimeError, match='simulated server failure'):
        asyncio.run(executor.run(settings))

    # Stopping/exiting run() must invalidate the configured credential.
    assert execution_access.validate(issued[0], workspace=str(tmp_path)) is False
    with pytest.raises(ValueError, match='not enabled'):
        execution_access.issue('pairing-2', str(tmp_path))
