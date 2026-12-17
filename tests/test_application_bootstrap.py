import asyncio
from contextlib import asynccontextmanager

import pytest
from mcp.server import MCPServer

from odessy import cli
from odessy.application.bootstrap import create_controller
from odessy.collaboration.config import CollaborationConfig
from odessy.config.deployment import model_tool_scope
from odessy.models.fake_model import FakeModel
from odessy.runtime.agent_loop import ExecutionTarget


@pytest.mark.anyio
async def test_resource_scope_can_close_from_a_later_http_task(monkeypatch, tmp_path):
    closed = asyncio.Event()
    server = MCPServer("scope-test")

    @asynccontextmanager
    async def tools(*args, **kwargs):
        with model_tool_scope(["time.now"]):
            try:
                yield (ExecutionTarget(server),)
            finally:
                closed.set()

    monkeypatch.setattr(cli, "_tool_servers", tools)
    monkeypatch.setattr("odessy.application.bootstrap.load_config", lambda: CollaborationConfig())
    controller = await create_controller(workspace=tmp_path, model=FakeModel())
    await asyncio.create_task(controller.close())
    assert closed.is_set()


@pytest.mark.anyio
async def test_failed_composition_closes_the_created_controller_ownership(monkeypatch, tmp_path):
    closed = asyncio.Event()

    @asynccontextmanager
    async def tools(*args, **kwargs):
        try:
            yield (ExecutionTarget(MCPServer("cleanup-test")),)
        finally:
            closed.set()

    def fail(*args, **kwargs):
        raise RuntimeError("composition failed")

    monkeypatch.setattr(cli, "_tool_servers", tools)
    monkeypatch.setattr("odessy.application.bootstrap.load_config", lambda: CollaborationConfig())
    monkeypatch.setattr("odessy.application.bootstrap.attach_delegation_bridge", fail)
    with pytest.raises(RuntimeError, match="composition failed"):
        await create_controller(workspace=tmp_path, model=FakeModel(), durable=False)
    assert closed.is_set()


@pytest.mark.anyio
async def test_managed_controller_close_releases_ownership_when_session_close_fails(monkeypatch, tmp_path):
    closed, jobs_closed = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def tools(*args, **kwargs):
        try:
            yield (ExecutionTarget(MCPServer("cleanup-close-test")),)
        finally:
            closed.set()

    monkeypatch.setattr(cli, "_tool_servers", tools)
    monkeypatch.setattr("odessy.application.bootstrap.load_config", lambda: CollaborationConfig())
    controller = await create_controller(workspace=tmp_path, model=FakeModel(), durable=False)
    original_close = controller.jobs.close

    async def close_jobs():
        jobs_closed.set()
        await original_close()

    async def failing_close(self):
        raise RuntimeError("session close failed")

    import odessy.application.session as session_module

    monkeypatch.setattr(controller.jobs, "close", close_jobs)
    monkeypatch.setattr(session_module.SessionController, "close", failing_close)
    with pytest.raises(RuntimeError, match="session close failed"):
        await controller.close()
    assert closed.is_set() and jobs_closed.is_set()


@pytest.mark.anyio
async def test_fake_model_profiles_and_peer_never_start_real_providers(monkeypatch, tmp_path):
    from odessy.collaboration.config import CollaborationSettings, ParticipantProfile

    server = MCPServer("offline")

    @asynccontextmanager
    async def tools(*args, **kwargs):
        yield (ExecutionTarget(server),)

    config = CollaborationConfig(CollaborationSettings(enabled=True), {
        "cloud": ParticipantProfile("cloud", "cloud", model="not-a-real-model", credential_env="MISSING_KEY")})
    monkeypatch.setattr(cli, "_tool_servers", tools)
    monkeypatch.setattr("odessy.application.bootstrap.load_config", lambda: config)
    controller = await create_controller(workspace=tmp_path, model=FakeModel(), use_fake_model=True)
    try:
        controller.select_model("cloud")
        assert isinstance(controller._model, FakeModel)
        response = await asyncio.to_thread(controller.collaboration.consult,
            participant="cloud", question="Anything", explicit=True)
        assert response["status"] == "ok"
        assert "Fake participant cloud" in response["answer"]
    finally:
        await controller.close()


@pytest.mark.anyio
async def test_composed_controller_question_continues_and_excludes_human_wait(monkeypatch, tmp_path):
    from odessy.runtime.types import ToolRequest, FinalResponse
    import time
    server = MCPServer('coordinator-question')
    seen = []

    class Model:
        def begin_turn(self, **kwargs):
            self.deadline = kwargs['deadline']
        def propose(self, text):
            return ToolRequest('user.ask', {'question': 'Which repository?', 'choices': ['Odessy', 'ICG'], 'allow_free_text': False})
        def respond_to_observation(self, text, observation):
            seen.append(observation.result)
            return FinalResponse('I will use ' + observation.result['answer'])

    @asynccontextmanager
    async def tools(*args, **kwargs):
        yield (ExecutionTarget(server),)
    monkeypatch.setattr(cli, '_tool_servers', tools)
    monkeypatch.setattr('odessy.application.bootstrap.load_config', lambda: CollaborationConfig())
    model = Model()
    controller = await create_controller(workspace=tmp_path, model=model)
    try:
        started = time.monotonic()
        turn = asyncio.create_task(controller.run_turn('Review my code'))

        async def wait_for_question():
            while not controller.pending_questions:
                await asyncio.sleep(.001)

        # asyncio.timeout is 3.11+; the project supports 3.10.
        await asyncio.wait_for(wait_for_question(), 3)
        question = controller.pending_questions[0]
        assert question['turn_id']
        await asyncio.sleep(.05)
        controller.answer_question(question['id'], 'Odessy')
        result = await turn
        assert result.final_text == 'I will use Odessy'
        assert seen[0]['source'] == 'human_information'
        assert time.monotonic() - started - model.deadline.elapsed > .04
    finally:
        await controller.close()


@pytest.mark.anyio
async def test_delegation_brief_resolves_after_persistent_composition_attaches(monkeypatch, tmp_path):
    from odessy.collaboration.config import CollaborationSettings
    from odessy.collaboration.tools import build_collaboration_server as build_server
    mounted = {}

    @asynccontextmanager
    async def tools(*args, **kwargs):
        yield (ExecutionTarget(MCPServer('offline-brief')),)

    def capture(*args, **kwargs):
        mounted['brief'] = kwargs['brief_provider']
        return build_server(*args, **kwargs)

    monkeypatch.setattr(cli, '_tool_servers', tools)
    monkeypatch.setattr('odessy.application.bootstrap.load_config',
                        lambda: CollaborationConfig(CollaborationSettings(enabled=True)))
    monkeypatch.setattr('odessy.application.bootstrap.build_collaboration_server', capture)
    controller = await create_controller(workspace=tmp_path, model=FakeModel(), durable=False)
    try:
        assert mounted['brief']('Review tests') == 'Review tests'
        controller._delegation_brief = lambda task: 'Approved memory: fixture\nTask: ' + task
        assert mounted['brief']('Review tests') == 'Approved memory: fixture\nTask: Review tests'
    finally:
        await controller.close()
