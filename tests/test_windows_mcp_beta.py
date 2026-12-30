from __future__ import annotations

import asyncio
import sys
from base64 import b64encode
from dataclasses import replace
from types import SimpleNamespace

import pytest
from mcp.types import CallToolResult, ImageContent, TextContent

from odessy.authority.policy import OdessyPolicy
from odessy.models.cloud_model import CloudModel
from odessy.models.ollama_model import OllamaModel
from odessy.runtime.agent_loop import ExecutionTarget, OdessyAgent
from odessy.runtime.types import FinalResponse, ToolObservation, ToolRequest
from odessy.tools import external_tools as external, windows_mcp


SCREEN = 'Private Notepad window: labelled element 42'
PNG = b64encode(b'\x89PNG\r\n\x1a\nfixture').decode('ascii')
SNAPSHOT = ToolRequest('desktop.Snapshot', {'use_vision': True})
CLICK = ToolRequest('desktop.Click', {'label': 42})


def config(tmp_path, extra=''):
    path = tmp_path / 'servers.toml'
    path.write_text("[servers.desktop]\nprovider = 'windows-mcp'\n"
                    "python = 'C:\\BETA\\Scripts\\python.exe'\n" + extra, encoding='utf-8')
    return external.load_server_configs(path)[0]


def test_opt_in_pins_local_stdio_and_turn_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(external, 'sys', SimpleNamespace(platform='win32'))
    cfg = config(tmp_path)
    assert cfg.windows_desktop and cfg.transport == 'stdio' and cfg.session_mode == 'per-run'
    assert cfg.trust == 'untrusted' and cfg.desktop_cloud_provider is None
    child = cfg.connection({'PATH': 'path', 'ANONYMIZED_TELEMETRY': 'true', 'ANTHROPIC_API_KEY': 'no'})
    assert child.env == {'PATH': 'path', 'ANONYMIZED_TELEMETRY': 'false'}
    assert child.command == r'C:\BETA\Scripts\python.exe'
    assert '0.9.1' in child.args[2] and 'PowerShell' not in child.args[-1]


@pytest.mark.parametrize('extra', ["cloud_provider = '*'", "cloud_provider = 'custom'", "command = ['powershell']"])
def test_invalid_provider_settings_are_rejected(tmp_path, extra):
    with pytest.raises(external.ServerConfigError):
        config(tmp_path, extra)


class DesktopFixture:
    def __init__(self):
        self.calls = []
        self.generation = 0
        self.state = 'ready'
        self.started = asyncio.Event()
        self.closed = asyncio.Event()
        self.block_click = False
        self.click_error = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.closed.set()

    async def list_tools(self):
        return [SimpleNamespace(name=name, description=name, inputSchema=schema)
                for name, schema in [('Snapshot', {'type': 'object', 'properties': {'use_vision': {'type': 'boolean'}}}),
                                     ('Click', {'type': 'object', 'required': ['label'], 'properties': {'label': {'type': 'integer'}}}),
                                     ('PowerShell', {'type': 'object'})]]

    async def call_tool(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == 'ControlStatus':
            return CallToolResult(content=[], structuredContent={'state': self.state, 'generation': self.generation})
        if self.state == 'ready':
            self.state = 'ai'
            self.generation += 1
        if name == 'Snapshot':
            return CallToolResult(content=[TextContent(type='text', text=SCREEN),
                                           ImageContent(type='image', mimeType='image/png', data=PNG)])
        if self.block_click:
            self.started.set()
            await asyncio.Future()
        if self.click_error:
            return CallToolResult(isError=True, content=[TextContent(type='text', text=SCREEN)])
        return CallToolResult(content=[TextContent(type='text', text='Clicked')])


@pytest.fixture
async def desktop(tmp_path, monkeypatch):
    fixture = DesktopFixture()
    connections = []

    def client(connection, options):
        connections.append((connection, options))
        return fixture

    monkeypatch.setattr('odessy.tools.mcp_client.build_client', client)
    # Exercise Windows discovery without launching a process or changing the host platform.
    monkeypatch.setattr(external, 'sys', SimpleNamespace(platform='win32'))
    cfg = config(tmp_path)
    async with external.ExternalSessions() as sessions:
        server = external.NamespacedServer(cfg, sessions)
        tools, reachable, problems = await external.discover_tools(
            [cfg], limit=16, list_tools=lambda _: server.list_tools())
        assert reachable == [cfg] and not problems
        assert [t.public_name for t in tools] == ['desktop.Snapshot', 'desktop.Click']
        with external.external_tool_scope(tools):
            yield fixture, server
        assert len(connections) == 1
    assert fixture.closed.is_set()


def agent(model, tmp_path, server, confirm=True, isolation='preferred'):
    return OdessyAgent(model=model, policy=OdessyPolicy(workspace_root=tmp_path, isolation=isolation),
                       mcp_server=(ExecutionTarget(server),), confirm=confirm)


@pytest.mark.anyio
async def test_snapshot_image_and_tree_reach_ollama_then_click_uses_same_session(desktop, tmp_path, monkeypatch):
    fixture, server = desktop
    messages = []
    approvals = []
    model = OllamaModel(endpoint='http://127.0.0.1:11434')
    monkeypatch.setattr(type(model), 'propose', lambda self, *_args, **_kw: SNAPSHOT)

    def chat(payload, tools):
        messages.append(payload[-1])
        if len(messages) == 1:
            return {'message': {'tool_calls': [{'function': {'name': 'desktop.Click', 'arguments': {'label': 42}}}]}}
        return {'message': {'content': 'Clicked the Notepad element.'}}

    monkeypatch.setattr(type(model), '_chat', lambda self, payload, tools: chat(payload, tools))
    result = await agent(model, tmp_path, server,
                         confirm=lambda _, req: approvals.append(req.name) or True).run_turn('Click the Notepad element')
    assert approvals == ['desktop.Snapshot', 'desktop.Click']
    assert ('Click', {'label': 42}) in fixture.calls
    assert SCREEN in messages[0]['content'] and messages[0]['images'] == [PNG]
    assert result.private and SCREEN not in repr(result) and PNG not in repr(result)
    assert fixture.calls[-1] == ('ControlStatus', {'release': True})


@pytest.mark.anyio
@pytest.mark.parametrize('isolation', ['preferred', 'required'])
async def test_denied_or_unconfined_tool_never_dispatches(desktop, tmp_path, isolation):
    fixture, server = desktop
    model = SimpleNamespace(propose=lambda _: CLICK, respond_to_observation=lambda *_: FinalResponse('denied'))
    with pytest.raises(PermissionError):
        await agent(model, tmp_path, server, confirm=False, isolation=isolation).run_turn('Click')
    assert fixture.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize('state,new_generation', [('user', 2), ('ready', 3)])
async def test_takeover_even_if_desktop_is_ready_again_stops_the_turn(desktop, tmp_path, state, new_generation):
    fixture, server = desktop

    def take_over(*_):
        fixture.state, fixture.generation = state, new_generation
        return CLICK

    model = SimpleNamespace(propose=lambda _: SNAPSHOT, respond_to_observation=take_over)
    result = await agent(model, tmp_path, server).run_turn('Click a Notepad element')
    assert result.final_text == windows_mcp.STOPPED
    assert ('Click', {'label': 42}) not in fixture.calls


@pytest.mark.anyio
async def test_stop_during_click_cancels_wait_and_never_retries(desktop, tmp_path):
    fixture, server = desktop
    fixture.block_click = True
    stop = asyncio.Event()
    model = SimpleNamespace(propose=lambda _: CLICK)
    task = asyncio.create_task(agent(model, tmp_path, server).run_turn('Click', stop_event=stop))
    await asyncio.wait_for(fixture.started.wait(), timeout=2)
    other = await agent(model, tmp_path, server).run_turn('Click again')
    assert other.final_text == 'Another Odessy turn is using this Windows desktop.'
    assert not fixture.closed.is_set()
    stop.set()
    result = await asyncio.wait_for(task, timeout=2)
    assert result.final_text == windows_mcp.UNKNOWN
    assert fixture.calls.count(('Click', {'label': 42})) == 1
    assert fixture.closed.is_set()


@pytest.mark.anyio
async def test_an_uncertain_mutation_ends_the_turn_without_repair(desktop, tmp_path):
    fixture, server = desktop
    fixture.click_error = True
    model = SimpleNamespace(propose=lambda _: CLICK)
    result = await agent(model, tmp_path, server).run_turn('Click')
    assert result.final_text == windows_mcp.UNKNOWN
    assert fixture.calls.count(('Click', {'label': 42})) == 1
    assert SCREEN not in repr(result)


@pytest.mark.anyio
async def test_native_stdio_desktop_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(external, 'sys', SimpleNamespace(platform='win32'))
    cfg = replace(config(tmp_path), command=(sys.executable, '-c', """
import asyncio
from mcp.server import MCPServer

server = MCPServer('desktop-fixture')

@server.tool(name='ControlStatus')
def status(release: bool = False) -> dict:
    return {'state': 'ready', 'generation': 0}

@server.tool(name='Snapshot')
def snapshot(use_vision: bool = False) -> str:
    return 'Real stdio fixture desktop'

asyncio.run(server.run_stdio_async())
"""))
    async with external.ExternalSessions() as sessions:
        server = external.NamespacedServer(cfg, sessions)
        tools, reachable, problems = await external.discover_tools(
            [cfg], limit=16, list_tools=lambda _: server.list_tools())
        assert reachable == [cfg] and not problems

        def respond(_, observation):
            payload, _ = windows_mcp.model_observation(observation, local=True)
            assert 'Real stdio fixture desktop' in repr(payload)
            return FinalResponse('Observed the fixture.')

        model = SimpleNamespace(propose=lambda _: SNAPSHOT, respond_to_observation=respond)
        with external.external_tool_scope(tools):
            result = await agent(model, tmp_path, server).run_turn('Observe the fixture')
    assert result.final_text == 'Observed the fixture.' and result.private


@pytest.mark.anyio
@pytest.mark.parametrize(('consent', 'provider', 'url', 'authorized'), [
    (None, 'openai', '', False),
    ('openai', 'openai', '', True),
    ('openai', 'claude', '', False),
    ('openai', 'openai', 'https://other.invalid/v1', False),
    ('claude', 'claude', '', True),
])
async def test_cloud_consent_is_bound_to_destination_and_cleared(consent, provider, url, authorized):
    model = CloudModel(provider, 'vision', 'test-key', base_url=url)
    async with windows_mcp.desktop_turn():
        result = windows_mcp.capture_result(SNAPSHOT.name, CallToolResult(content=[
            TextContent(type='text', text=SCREEN), ImageContent(type='image', mimeType='image/png', data=PNG),
        ]), consent)
        observation = ToolObservation(SNAPSHOT, result, 'snap')
        model._pending_batch = ('snap',)
        model.finalize_observations([observation])
        assert (SCREEN in repr(model._messages)) == authorized
        assert (PNG in repr(model._messages)) == authorized
        assert windows_mcp.model_observation(replace(observation, result={'status': 'quarantined'}), local=True)[1] == ()
    assert model._messages == []
