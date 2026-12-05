"""Two simulated SSH devices through the production agent and approval path."""
import asyncio
import base64
import hashlib
import sys
from types import SimpleNamespace

import pytest

from odessy.authority.policy import OdessyPolicy
from odessy.runtime.agent_loop import ExecutionTarget, OdessyAgent
from odessy.runtime.execution_target import ExecutionTargetResolver
from odessy.runtime.types import FinalResponse, ToolRequest
from odessy.ssh.identity import SshHost
from odessy.tools.ssh_executor import SshExecutionConnection, SshFleetServer, add, clear, connections, disconnect

KEY = base64.b64encode(b'fixture-host-key').decode()
FP = 'SHA256:' + base64.b64encode(hashlib.sha256(b'fixture-host-key').digest()).decode().rstrip('=')

@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    clear()
    monkeypatch.setattr('odessy.tools.ssh_executor.read_identity', lambda *a, **kw: SimpleNamespace(fingerprints=(('ed25519', FP),)))
    yield
    clear()

def device(alias, name=None):
    return SshExecutionConnection(SshHost(alias, alias + '.example', 'tester'), name or alias, FP, public_keys=(('ssh-ed25519', KEY),))

def test_same_agent_discovers_later_devices_and_routes_exact_approved_host(tmp_path, monkeypatch):
    from odessy.config.deployment import model_tool_scope
    from odessy.tools.tool_contracts import build_openai_tools
    async def run():
        fleet = SshFleetServer()
        first, second = device('a', 'Lab workstation'), device('b', 'Raspberry Pi')
        spawned, plans = [], []
        original = SshExecutionConnection.server
        def server(connection):
            result = original(connection)
            async def spawn(*args, **kwargs):
                spawned.append(connection.host.alias)
                return await asyncio.create_subprocess_exec(sys.executable, '-c', "print('fixture-" + connection.host.alias + "')", **kwargs)
            result.spawn = spawn
            return result
        monkeypatch.setattr(SshExecutionConnection, 'server', server)
        class Model:
            def propose(self, text, **kwargs):
                tools = build_openai_tools()
                ssh = next(t for t in tools if t['function']['name'] == 'ssh.run')['function']
                if any(c.host.alias == 'a' for c in connections()):
                    assert 'Lab workstation' in ssh['description']
                if text == 'b':
                    assert 'Raspberry Pi' in ssh['description']
                return ToolRequest('ssh.run', {'target': text, 'command': 'hostname'})
            def respond_to_observation(self, text, observation):
                return FinalResponse(observation.result['stdout'])
        async def approve(plan):
            plans.append(plan)
            return True
        agent = OdessyAgent(model=Model(), policy=OdessyPolicy(tmp_path), mcp_server=ExecutionTarget(fleet), confirm_action=approve)
        with model_tool_scope(['ssh.run']):
            assert not build_openai_tools()
            add(first)
            assert 'fixture-a' in (await agent.run_turn('a')).final_text
            add(second)
            assert 'fixture-b' in (await agent.run_turn('b')).final_text
            disconnect(first.connection_id)
            assert 'fixture-b' in (await agent.run_turn('b')).final_text
        assert spawned == ['a', 'b', 'b']
        assert [p['target_identity']['host'] for p in plans] == ['a', 'b', 'b']
        assert [p['target_identity']['connection_id'] for p in plans] == [first.connection_id, second.connection_id, second.connection_id]
        assert all(p['arguments']['command'] == 'hostname' for p in plans)
    asyncio.run(run())

@pytest.mark.parametrize('target', [None, '', 'missing'])
def test_ambiguous_or_unknown_target_fails_before_dispatch(target):
    add(device('a')); add(device('b'))
    with pytest.raises(PermissionError):
        SshFleetServer().resolve({'target': target, 'command': 'hostname'})

@pytest.mark.parametrize('change', ['reconnect', 'disconnect', 'target'])
def test_approval_cannot_survive_reconnect_revoke_or_retarget(tmp_path, monkeypatch, change):
    async def run():
        first, second = device('a'), device('b')
        add(first); add(second)
        request = ToolRequest('ssh.run', {'target': 'a', 'command': 'hostname'})
        original = SshExecutionConnection.server
        spawns = []
        def server(c):
            result = original(c)
            async def spawn(*args, **kwargs):
                spawns.append(args)
                raise AssertionError('stale approval dispatched')
            result.spawn = spawn
            return result
        monkeypatch.setattr(SshExecutionConnection, 'server', server)
        class Model:
            def propose(self, text, **kwargs): return request
        async def approve(plan):
            if change == 'target': request.arguments['target'] = 'b'
            else:
                disconnect(first.connection_id)
                if change == 'reconnect': add(device('a'))
            return True
        agent = OdessyAgent(model=Model(), policy=OdessyPolicy(tmp_path), mcp_server=ExecutionTarget(SshFleetServer()), confirm_action=approve)
        try:
            await agent.run_turn('hostname on a')
        except PermissionError:
            pass
        assert not spawns
    asyncio.run(run())

def test_single_device_compatibility_and_local_identity():
    first, second = device('a'), device('b')
    add(first)
    fleet = SshFleetServer()
    resolver = ExecutionTargetResolver((fleet,))
    request = ToolRequest('ssh.run', {'command': 'hostname'})
    before = resolver.identity(request, {'ssh.run': (None, fleet)})
    assert before['host'] == 'a'
    add(second)
    with pytest.raises(PermissionError): resolver.identity(request, {'ssh.run': (None, fleet)})
    local = object()
    assert ExecutionTargetResolver((local,)).identity(ToolRequest('terminal.run', {'command': 'hostname'}), {'terminal.run': (None, local)})['host'] == 'local'
    disconnect(first.connection_id)
    assert connections() == (second,)


def test_authenticated_same_session_typed_and_voice_share_fleet_approvals(tmp_path, monkeypatch):
    import httpx
    from odessy.application.api import create_app
    from odessy.application.desktop_voice import DesktopVoice
    from odessy.application.session import SessionController
    from odessy.monitoring.settings import MonitoringSettings
    class Audio:
        async def start(self): pass
        async def finish(self): return 'b'
        async def cancel(self): pass
        async def close(self): pass
    original = SshExecutionConnection.server
    def server(connection):
        result = original(connection)
        async def spawn(*args, **kwargs):
            return await asyncio.create_subprocess_exec(sys.executable, '-c', "print('fixture-" + connection.host.alias + "')", **kwargs)
        result.spawn = spawn
        return result
    monkeypatch.setattr(SshExecutionConnection, 'server', server)
    class Model:
        def propose(self, text, **kwargs): return ToolRequest('ssh.run', {'target': text, 'command': 'hostname'})
        def respond_to_observation(self, text, observation): return FinalResponse(observation.result['stdout'])
    def factory():
        controller = SessionController(model_factory=lambda _: Model(), profiles={'local': {}},
            agent_factory=lambda model, **kw: OdessyAgent(model=model, policy=OdessyPolicy(tmp_path),
                mcp_server=ExecutionTarget(SshFleetServer()), confirm_action=controller.confirm_action))
        controller._ssh_command_fleet = True
        return controller
    async def run():
        voice = DesktopVoice(Audio, host='fixture')
        monitor = SimpleNamespace(settings=MonitoringSettings())
        app = create_app(factory, token='fixture-token', monitoring=monitor, desktop_voice=voice)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer fixture-token'}) as client:
            sid = (await client.post('/v1/sessions')).json()['id']
            route = '/v1/sessions/' + sid
            assert (await client.get(route)).json()['ssh_command_targets'] == []
            add(device('a')); add(device('b'))
            for alias in ['a', 'b']:
                if alias == 'a':
                    response = await client.post(route + '/turns', json={'text': alias})
                else:
                    capture = (await client.post(route + '/voice', json={'action': 'start_capture'})).json()
                    response = await client.post(route + '/voice', json={'action': 'finish_capture', 'capture_id': capture['capture_id']})
                assert response.status_code in (200, 202), response.text
                controller = app.state.sessions[sid]
                for _ in range(150):
                    if controller.pending_approvals: break
                    await asyncio.sleep(.01)
                assert controller.pending_approvals, (alias, [(e['type'], e['data']) for e in controller.public_snapshot()['events'] if e['type'] in ('error', 'audio_error', 'voice_transcript', 'voice_test_result')])
                plan = controller.pending_approvals[0]
                assert plan['target_identity']['host'] == alias
                assert plan['arguments'] == {'target': alias, 'command': 'hostname'}
                reply = await client.post(route + '/approvals/' + plan['id'], json={'approved': True})
                assert reply.status_code == 200, reply.text
                await asyncio.gather(*app.state.turn_tasks.values())
                state = (await client.get(route)).json()
                assert 'fixture-' + alias in str(state['history'])
                assert state['id'] == sid
            first = connections()[0]
            removed = await client.delete('/v1/ssh/execution', params={'connection_id': first.connection_id})
            assert [c['target'] for c in removed.json()['connections']] == ['b']
            assert (await client.delete('/v1/ssh/execution', params={'connection_id': 'stale'})).status_code == 409
            await client.delete(route)
        await voice.close()
        app.state.ssh_connections.close()
    asyncio.run(run())


def test_failed_addition_and_monitor_removal_preserve_other_grants(tmp_path, monkeypatch):
    from dataclasses import replace
    from odessy.application.ssh_connections import SshConnections, SshConnectionError
    from odessy.monitoring.settings import MonitoringSettings
    async def run():
        class Monitor:
            settings = MonitoringSettings(ssh_alias='b', ssh_temporary=True)
            async def reconfigure(self, settings): self.settings = settings
        first, second = device('a'), device('b')
        add(first); add(second)
        manager = SshConnections(Monitor())
        async def failed(*args, **kwargs): raise SshConnectionError('Login failed')
        manager._save = failed
        with pytest.raises(SshConnectionError): await manager.connect('c')
        assert connections() == (first, second)
        await manager.remove()
        assert connections() == (first,)
        assert second.revoked
        manager.close()
    asyncio.run(run())


def test_direct_devices_on_same_address_have_distinct_ports():
    first = SshExecutionConnection(SshHost('tester@gateway.example', 'gateway.example', 'tester', port=2222), 'First computer', FP)
    second = SshExecutionConnection(SshHost('tester@gateway.example', 'gateway.example', 'tester', port=2223), 'Second computer', FP)
    add(first); add(second)
    fleet = SshFleetServer()
    assert first.public()['target'] != second.public()['target']
    assert fleet.resolve({'target': 'tester@gateway.example:2222'}) is first
    assert fleet.resolve({'target': 'tester@gateway.example:2223'}) is second
    disconnect(first.connection_id)
    assert fleet.resolve({'target': 'tester@gateway.example:2223'}) is second


@pytest.mark.parametrize("alias", ["tester@gateway.example", "gateway"])
def test_monitor_disconnect_preserves_other_port_on_same_alias(alias):
    from odessy.application.ssh_connections import SshConnections
    from odessy.monitoring.settings import MonitoringSettings

    async def run():
        class Monitor:
            settings = MonitoringSettings(ssh_alias=alias, ssh_port=2223, ssh_temporary=True)
            async def reconfigure(self, settings): self.settings = settings

        first = SshExecutionConnection(SshHost(alias, "gateway.example", "tester", port=2222), "First computer", FP)
        second = SshExecutionConnection(SshHost(alias, "gateway.example", "tester", port=2223), "Second computer", FP)
        add(first); add(second)
        manager = SshConnections(Monitor())
        await manager.remove()
        assert connections() == (first,)
        assert second.revoked
        assert SshFleetServer().resolve({"target": first.target}) is first
        manager.close()

    asyncio.run(run())


def test_tool_instructions_preserve_port_qualified_target():
    from dataclasses import replace
    from odessy.tools.tool_contracts import tool_description
    lab = device('lab', 'Lab workstation')
    lab.host = replace(lab.host, port=10015)
    add(lab)
    description = tool_description('ssh.run')
    assert 'lab:10015' in description
    assert 'including its port suffix' in description
    assert 'never shorten' in description


def test_same_agent_keeps_laptop_available_with_multiple_ssh_devices(tmp_path, monkeypatch):
    from odessy.config.deployment import model_tool_scope
    class Laptop:
        async def list_tools(self):
            return [SimpleNamespace(name='terminal.run', inputSchema={
                'type': 'object', 'properties': {'command': {'type': 'string'}},
                'required': ['command']})]
        async def call_tool(self, name, arguments, *, before_dispatch=None):
            if before_dispatch is not None:
                before_dispatch()
            assert name == 'terminal.run' and arguments['command'] == 'hostname'
            return SimpleNamespace(structured_content={
                'status': 'ok', 'stdout': 'fixture-laptop', 'exit_code': 0}, is_error=False)
    original = SshExecutionConnection.server
    def server(connection):
        result = original(connection)
        async def spawn(*args, **kwargs):
            return await asyncio.create_subprocess_exec(
                sys.executable, '-c', "print('fixture-" + connection.host.alias + "')", **kwargs)
        result.spawn = spawn
        return result
    monkeypatch.setattr(SshExecutionConnection, 'server', server)
    class Model:
        def propose(self, text, **kwargs):
            return ToolRequest('terminal.run', {'command': 'hostname'}) if text == 'laptop' else ToolRequest(
                'ssh.run', {'target': text, 'command': 'hostname'})
        def respond_to_observation(self, text, observation):
            return FinalResponse(observation.result['stdout'])
    async def run():
        plans = []
        async def approve(plan):
            plans.append(plan)
            return True
        first, second = device('a'), device('b')
        add(first)
        agent = OdessyAgent(model=Model(), policy=OdessyPolicy(tmp_path),
            mcp_server=(ExecutionTarget(Laptop()), ExecutionTarget(SshFleetServer())),
            confirm_action=approve)
        with model_tool_scope(['terminal.run', 'ssh.run']):
            for target in ('laptop', 'a'):
                assert 'fixture-' + target in (await agent.run_turn(target)).final_text
            add(second)
            for target in ('laptop', 'b'):
                assert 'fixture-' + target in (await agent.run_turn(target)).final_text
            disconnect(first.connection_id)
            for target in ('laptop', 'b'):
                assert 'fixture-' + target in (await agent.run_turn(target)).final_text
        assert [plan['target_identity']['host'] for plan in plans] == [
            'local', 'a', 'local', 'b', 'local', 'b']
    asyncio.run(run())
