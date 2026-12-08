import asyncio

import pytest

from odessy.authority.policy import OdessyPolicy
from odessy.config.deployment import model_tool_scope
from odessy.devices.simulated import DeviceFixtureModel, DeviceFleetServer, SimulatedFleet
from odessy.runtime.agent_loop import ExecutionTarget, OdessyAgent
from odessy.runtime.types import ToolRequest


@pytest.mark.parametrize('alias,device_id', [('atlas', 'sim-atlas-001'), ('nova', 'sim-nova-002')])
def test_exact_device_approval_and_structured_result(tmp_path, alias, device_id):
    async def run():
        fleet, plans, events = SimulatedFleet(), [], []
        server = DeviceFleetServer(fleet, lambda: 'chat-a', lambda kind,data: events.append((kind,data)))
        async def approve(plan):
            plans.append(plan)
            assert plan['operation'] == 'device.status'
            assert plan['arguments'] == {'device_id': device_id}
            assert plan['target_identity']['session_id'] == 'chat-a'
            assert plan['target_identity']['device_id'] == device_id
            return True
        agent = OdessyAgent(model=DeviceFixtureModel(fleet), policy=OdessyPolicy(tmp_path),
                            mcp_server=ExecutionTarget(server), confirm_action=approve)
        with model_tool_scope(['device.status']):
            result = await agent.run_turn('check status on ' + alias)
        assert len(plans) == len(fleet.jobs) == 1
        assert fleet.jobs[0].result == {'connected': True, 'health': 'ok', 'simulated': True}
        assert fleet.jobs[0].device_id == device_id
        assert alias in result.final_text
        assert device_id not in result.final_text
        assert fleet.jobs[-1].device_id == device_id
        assert [e[1]['message'].split()[1] for e in events] == ['running', 'completed']
    asyncio.run(run())


@pytest.mark.parametrize('change', ['reject', 'disconnect', 'reconnect', 'target', 'session'])
def test_rejected_or_stale_approval_never_dispatches(tmp_path, change):
    async def run():
        fleet = SimulatedFleet()
        session = ['chat-a']
        server = DeviceFleetServer(fleet, lambda: session[0])
        request = ToolRequest('device.status', {'device_id': 'sim-atlas-001'})
        class Model(DeviceFixtureModel):
            def propose(self, *a, **kw): return request
        async def approve(plan):
            if change == 'disconnect': fleet.set_connected('sim-atlas-001', False)
            if change == 'reconnect':
                fleet.set_connected('sim-atlas-001', False)
                fleet.set_connected('sim-atlas-001', True)
            if change == 'target': request.arguments['device_id'] = 'sim-nova-002'
            if change == 'session': session[0] = 'chat-b'
            return change != 'reject'
        agent = OdessyAgent(model=Model(fleet), policy=OdessyPolicy(tmp_path),
                            mcp_server=ExecutionTarget(server), confirm_action=approve)
        with model_tool_scope(['device.status']):
            try:
                await agent.run_turn('atlas status')
            except PermissionError:
                pass
        assert fleet.jobs == []
    asyncio.run(run())


def test_ambiguity_and_disconnected_device_do_not_fall_back():
    fleet = SimulatedFleet()
    model = DeviceFixtureModel(fleet)
    assert model.propose('device status').name == 'user.ask'
    assert model.propose('atlas and nova status').name == 'user.ask'
    fleet.set_connected('sim-atlas-001', False)
    assert 'disconnected' in model.propose('atlas status').text
    assert 'atlas is disconnected' in model.propose('atlas status').text
    assert not fleet.jobs
    with pytest.raises(PermissionError): fleet.resolve({'device_id': 'sim-atlas-001'})
    with pytest.raises(PermissionError): fleet.resolve({})


def test_adapter_requires_authority_callback():
    async def run():
        fleet = SimulatedFleet()
        with pytest.raises(PermissionError):
            await DeviceFleetServer(fleet, lambda: 'a').call_tool('device.status', {'device_id': 'sim-atlas-001'})
        assert not fleet.jobs
    asyncio.run(run())


def test_simulator_contracts_are_scoped_to_the_mounted_device_server():
    from odessy.config.deployment import model_tool_names
    from odessy.tools.tool_contracts import (
        DEVICE_SCHEMAS, TOOL_REQUEST_SCHEMAS, build_openai_tools,
        render_tool_contracts, validate_tool_arguments,
    )

    names = {'device.status', 'device.image'}
    assert not names.intersection(TOOL_REQUEST_SCHEMAS)
    assert not names.intersection(model_tool_names())
    assert not names.intersection(t['function']['name'] for t in build_openai_tools())
    server = DeviceFleetServer(SimulatedFleet(), lambda: 'chat-a')
    tools = asyncio.run(server.list_tools())
    assert {tool.name for tool in tools} == names
    with model_tool_scope(names):
        assert set(model_tool_names()) == names
        assert {t['function']['name'] for t in build_openai_tools()} == names
        assert all(name + ':' in render_tool_contracts() for name in names)
        for tool in tools:
            assert tool.inputSchema == DEVICE_SCHEMAS[tool.name]
            validate_tool_arguments(tool.name, {'device_id': 'sim-atlas-001'})
            with pytest.raises(ValueError):
                validate_tool_arguments(tool.name, {})
    assert not names.intersection(model_tool_names())
