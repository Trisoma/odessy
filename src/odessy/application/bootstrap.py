"""CLI and HTTP composition share the same session and participant boundaries."""
from __future__ import annotations

import asyncio
import inspect
from contextlib import asynccontextmanager
from pathlib import Path
import sys

from odessy.application.session import SessionController, parse_session_command
from odessy.authority.audit import current_audit, audit_scope
from odessy.collaboration.audit_bridge import attach_delegation_bridge
from odessy.collaboration.config import load_config
from odessy.collaboration.context import collaboration_scope, delegation_turn_scope
from odessy.collaboration.jobs import JobManager
from odessy.collaboration.participants import CollaborationService
from odessy.collaboration.tools import authorized_remote_targets, build_collaboration_server
from odessy.config.deployment import model_tool_scope
from odessy.runtime.agent_loop import ExecutionTarget
from odessy.runtime.types import AgentTurnResult
from odessy.tools.external_tools import NamespacedServer


class OwnedResources:
    """Enter and exit task-bound MCP/context scopes in their owning task."""
    def __init__(self, factory):
        from odessy.tools.persistent_sessions import current_persistent_sessions
        self._persistent_sessions = current_persistent_sessions()
        self.ready = asyncio.get_running_loop().create_future()
        self.closing = asyncio.Event()
        self.task = asyncio.create_task(self._own(factory))

    async def _own(self, factory):
        from odessy.tools.persistent_sessions import persistent_sessions_scope
        try:
            with persistent_sessions_scope(self._persistent_sessions):
                async with factory() as servers:
                    from odessy.tools.external_tools import external_tools
                    self.ready.set_result((servers, tuple(external_tools()), current_audit()))
                    await self.closing.wait()
        except BaseException as exc:
            if not self.ready.done():
                self.ready.set_exception(exc)
            else:
                raise

    async def aclose(self):
        self.closing.set()
        await self.task


class ManagedController(SessionController):
    def __init__(self, *, resources, turn_lock=None, **kwargs):
        self.resources, self.turn_lock = resources, turn_lock
        super().__init__(**kwargs)

    async def run_turn(self, *args, **kwargs):
        if self.turn_lock is None:
            return await super().run_turn(*args, **kwargs)
        # One coordinator generation pipeline per service process also keeps the
        # process ledger's turn reporting and edge GPU residency unambiguous.
        if self.turn_lock.locked():
            raise RuntimeError("Another session is using the coordinator; try again after it finishes")
        async with self.turn_lock:
            return await super().run_turn(*args, **kwargs)

    async def close(self):
        try:
            await super().close()
        finally:
            try:
                if self.jobs is not None:
                    await self.jobs.close()
            finally:
                await self.resources.aclose()


def _caller_omitted(selection):
    """True when the caller expressed no engine, so the environment must not decide.

    ``None`` and an empty string/mapping are omission. A :class:`RuntimeSelection` is an
    explicit choice by construction.
    """
    if selection is None:
        return True
    if isinstance(selection, str):
        return not selection.strip()
    if isinstance(selection, dict):
        return not selection.get('engine')
    return False


def restored_runtime_selection(runtime_selection, record):
    """Which engine a restore uses: the one that wrote the record, never the default.

    A caller may name the record's engine explicitly. Naming a *different* one is refused
    here — before any engine is built or any credential resolved — because continuing a
    conversation on another backend is a silent reinterpretation of its history. When the
    caller names nothing, the record still decides; only a record that predates engine
    identity falls back to the caller's resolution.

    The environment is deliberately not consulted for the "caller named nothing" case:
    ``ODESSY_RUNTIME_ENGINE`` is an installation default for *new* sessions, not a request
    to reinterpret an existing conversation. It is also not parsed, so an invalid
    configured default cannot block a restore that the record already answers.
    """
    from odessy.application.durable import RuntimeSessionUnavailable
    from odessy.runtime_backends.selection import resolve_selection

    recorded = str((record or {}).get('engine', {}).get('name') or '') if isinstance(record, dict) else ''
    if not recorded:
        return runtime_selection
    if _caller_omitted(runtime_selection):
        return recorded
    requested = resolve_selection(runtime_selection)
    if requested.engine != recorded:
        raise RuntimeSessionUnavailable(
            'engine_mismatch',
            f'the session belongs to the {recorded!r} engine, not {requested.engine!r}')
    return recorded


async def create_controller(*, workspace=None, model=None, backend=None, use_fake_model=False,
                            selected_profile=None, interactive=False, turn_lock=None,
                            mode="text", durable=True, restore=None, runtime_selection=None, simulated_fleet=None, hardware=None):
    """``mode`` sets the per-turn model-call default: ``voice`` for spoken turns,
    ``text`` (the default) for typed turns and the session API.

    ``runtime_selection`` is the engine this *new* session runs. ``None`` keeps the existing
    resolution order (``ODESSY_RUNTIME_ENGINE``, else legacy), so an installation that never
    chooses a runtime is unchanged. ``restore`` continues an existing record by id: the
    engine is the one the record names, and a caller that explicitly asks for a different
    one is refused rather than silently switching the conversation's backend.

    ``durable`` enables the application's own session records (a :class:`SessionStore`, a
    directory, ``True`` for the default location, or ``False``). ``restore`` continues an
    existing record by id: the engine is asked to resume the runtime session that record names,
    and a record that cannot be read or cannot be resumed is refused rather than replaced by a
    fresh session under the same identity.
    """
    from odessy.application.durable import (
        RuntimeSessionUnavailable,
        SessionStore,
        default_store,
    )
    store = None
    if durable not in (None, False):
        store = durable if isinstance(durable, SessionStore) else default_store()
    restore_request, restored_id, recorded_profile = None, None, ''
    if restore is not None:
        if store is None:
            raise RuntimeSessionUnavailable('disabled',
                                            'durable sessions are disabled in this process')
        try:
            loaded = store.load(str(restore))
        except ValueError as error:
            raise RuntimeSessionUnavailable('invalid_id', str(error)) from error
        if not loaded.usable:
            raise RuntimeSessionUnavailable(loaded.verdict, loaded.reason)
        record = loaded.record
        runtime = record.get('runtime') or {}
        restored_id = loaded.session
        restore_request = {'runtime_session': runtime.get('session_id') or '',
                           'workspace': runtime.get('workspace') or '',
                           'identity': dict((record.get('engine') or {}).get('identity') or {}),
                           # The tools this session actually had, verified at creation. A
                           # restore refuses an observed gap rather than trusting that the
                           # same servers were asked for again.
                           'tools': runtime.get('tools')}
        candidate = record.get('profile')
        # Applied below, once ``profiles`` exists: the record's profile name is only usable
        # after this launch has resolved its own profile table.
        recorded_profile = candidate if isinstance(candidate, str) else ''
    if restore is not None:
        # A restored session keeps the backend that wrote its history. The caller may name
        # the same engine explicitly; naming a different one is a refusal, never a switch.
        runtime_selection = restored_runtime_selection(runtime_selection, record)
    from odessy import cli
    from odessy.tools.ssh_executor import current as current_ssh_execution
    from odessy.runtime_backends.selection import resolve_selection
    is_custom = resolve_selection(runtime_selection).engine == 'legacy'
    if hardware is not None and simulated_fleet is not None:
        raise ValueError('Choose either live hardware or an explicit simulation.')
    device_fleet = simulated_fleet if simulated_fleet is not None else hardware if is_custom else None
    if current_ssh_execution() is not None and not is_custom:
        raise ValueError('SSH command execution preview requires the Custom runtime. Disconnect SSH execution to use Harness.')
    configured_workspace = workspace is not None
    workspace = Path(workspace or Path.cwd()).resolve()
    config = load_config()
    from odessy.models.usage import process_ledger
    process_ledger(allow_profile_prices=any(
        profile.adapter == 'cloud' and profile.pricing is not None
        for profile in config.participants.values()))
    service = CollaborationService(config)
    if use_fake_model:
        for name in config.participants:
            service.register_adapter(name, lambda profile, question, context:
                f"[Fake participant {profile.name}] Offline advice for: {question}")
    model = model if model is not None else cli._build_model(use_fake_model, backend=backend)
    profiles = {"current": {"name": "current", "model": getattr(model, "model", type(model).__name__)},
                "auto": {"name": "auto", "adapter": "auto"},
                "local": {"name": "local", "adapter": "lfm"}}
    profiles.update({name: profile.public_dict() for name, profile in config.participants.items()
                     if profile.adapter in {"cloud", "ollama", "lfm", "auto"}})
    if recorded_profile and recorded_profile in profiles:
        # The model profile the record was written with, when this build still has it.
        selected_profile = recorded_profile

    def model_factory(name):
        if name == "current":
            return account_model(model, name)
        if use_fake_model:
            return cli._build_model(True)
        if name in config.participants:
            return account_model(service.build_model(name), name)
        return account_model(cli._build_model(use_fake_model, backend="auto" if name == "auto" else "lfm"), name)

    def account_model(chosen, name):
        from odessy.models.cloud_model import CloudModel
        from odessy.models.failover import FailoverModel, build_cloud_model_with_failover
        from odessy.models.routed_model import RoutedModel
        from odessy.models.usage import process_ledger
        if isinstance(chosen, CloudModel) and chosen.usage is None:
            ledger = process_ledger()
            chosen.usage = ledger.for_profile(name, chosen.provider, chosen.model, ledger.pricing)
        if isinstance(chosen, FailoverModel):
            for _, child in chosen.candidates:
                account_model(child, name)
        if isinstance(chosen, RoutedModel) and not getattr(chosen, '_profile_accounting', False):
            original = chosen._factories['cloud']
            chosen._factories['cloud'] = lambda: account_model(
                original() if original else build_cloud_model_with_failover(chosen.config.cloud_backend), name + '.cloud')
            chosen._profile_accounting = True
        return chosen

    if interactive:
        def print_consultation(event):
            print(f"[odessy] Consultation {event['participant']}: {event['status']} "
                  f"({event.get('reason') or 'participant response received'})", file=sys.stderr, flush=True)
        service.event_sink = print_consultation

    resources = OwnedResources(lambda: cli._tool_servers(workspace, cloud=cli.model_uses_cloud(model)))
    controller = None
    try:
        servers, externals, audit = await resources.ready
        # Capture context-local tool admission now; callbacks may run in later API
        # tasks. Each turn re-enters these exact scopes instead of leaking trust.
        def review_job(job):
            # Loaded per review, so a hooks file changed since start-up is caught here
            # too (load_hooks reports it as tampered, and the review blocks the job).
            from pathlib import Path
            from odessy.runtime.hooks import load_hooks
            # A remote job's folder is not on this machine; its rules apply as here.
            where = Path(job.get('workspace') or workspace)
            hooks = load_hooks(where if where.is_dir() else workspace)
            return hooks.review_changes(job['changed_files']) if hooks is not None else []

        jobs = JobManager(config.participants, remote_targets=authorized_remote_targets(servers), review=review_job)
        from odessy.collaboration.context import ApprovalGrants
        grants = ApprovalGrants()
        loop = asyncio.get_running_loop()

        def coding_advice(profile, question, context):
            future = asyncio.run_coroutine_threadsafe(jobs.consult(profile, question, context), loop)
            try:
                return future.result(timeout=profile.timeout + 10)
            except BaseException:
                future.cancel()
                raise

        for adapter in ("codex", "claude_code", "custom_agent"):
            service.register_adapter(adapter, coding_advice)

        def delegation_brief(task):
            provider = getattr(controller, "_delegation_brief", None)
            return provider(task) if callable(provider) else task

        if config.settings.enabled:
            servers = (*servers, ExecutionTarget(build_collaboration_server(
                service, jobs, grants=grants, brief_provider=delegation_brief)))
        from odessy.interaction.tools import build_interaction_server
        servers = (*servers, ExecutionTarget(build_interaction_server(lambda: controller.interactions)))
        if device_fleet is not None:
            from odessy.devices.simulated import DeviceFleetServer
            device_options = {}
            if device_fleet is hardware:
                device_options['turn_id'] = lambda: controller.interactions.turn_id
            device_server = getattr(device_fleet, "server_factory", DeviceFleetServer)(
                device_fleet, lambda: controller.id, lambda kind, data: controller.emit(kind, data),
                conversation_id=lambda: getattr(controller, "_conversation_id", None),
                recorded_turn_id=lambda: getattr(
                    getattr(controller, "_conversation_recorder", None), "turn_id", None),
                **device_options)
            servers = (*servers, ExecutionTarget(device_server))
        names = []
        for target in servers:
            server = target.server if isinstance(target, ExecutionTarget) else target
            if isinstance(server, NamespacedServer):
                continue
            if callable(getattr(server, 'list_tools', None)) and not isinstance(server, str):
                tools = await server.list_tools()
            else:
                from odessy.tools.mcp_client import build_client

                async with build_client(server) as client:
                    tools = await client.list_tools()
            names.extend(tool.name for tool in getattr(tools, "tools", tools))

        def delegation_origin():
            conversation_id = getattr(controller, '_conversation_id', None)
            recorder = getattr(controller, '_conversation_recorder', None)
            if is_custom and conversation_id and controller.interactions.turn_id:
                turn_id = getattr(recorder, 'turn_id', None) or controller.interactions.turn_id
                return {'session_id': controller.id, 'conversation_id': conversation_id, 'turn_id': turn_id}
            return None

        def agent_factory(chosen, confirm=None):
            agent = cli._build_agent(workspace, chosen, servers, mode=mode)
            agent._confirm_action = controller.confirm_action
            inspector = getattr(controller, '_workspace_inspector', None)
            if inspector is not None:
                from odessy.application.workspace_inspector import bind_write_review
                async def bind_review(plan, request):
                    return await bind_write_review(plan, request, inspector, controller.id,
                                                   sanitize=controller._public)
                agent._bind_action_review = bind_review
            agent._delegation_jobs = jobs
            agent._delegation_grants = grants
            # Composed sessions authorize only through the shared broker. Legacy
            # direct OdessyAgent users retain their existing confirmation seam.
            agent._confirm = False
            agent._confirm_batch = None
            agent._approver = None
            return ScopedAgent(agent, service, names, externals, audit,
                               delegation_origin=delegation_origin, sanitize=controller._public)

        controller = ManagedController(resources=resources, turn_lock=turn_lock, model_factory=model_factory,
            agent_factory=agent_factory, profiles=profiles, selected_profile=selected_profile or "current",
            collaboration=service, jobs=jobs, config=config, audit=audit,
            durable=store, session_id=restored_id, resume=restore_request,
            runtime_selection=runtime_selection)
        if device_fleet is not None:
            controller._device_inventory = device_fleet.inventory
            controller._live_device_inventory = device_fleet is hardware
        from odessy.tools.ssh_executor import SshFleetServer
        controller._ssh_command_fleet = any(
            isinstance(target, ExecutionTarget) and isinstance(target.server, SshFleetServer)
            for target in servers)
        # Only an explicitly configured local root may be exposed to inspection.
        if configured_workspace:
            from odessy.runtime.hooks import load_hooks
            controller._workspace_policy_factory = lambda: cli._build_policy(workspace, load_hooks(workspace))
            controller._workspace_root = workspace
            from odessy.tools.lan_executor import current as local_target
            from odessy.config.deployment import deployment_mode
            controller._workspace_authorized = lambda: local_target() is None and deployment_mode() == 'single'

        if interactive:
            from odessy.interaction.terminal import TerminalInteractionHandler, TerminalUnavailable
            keyboard = TerminalInteractionHandler(controller.interactions, stop_turn=controller.stop)
            async def terminal_interaction(entry):
                try:
                    await keyboard(entry)
                except TerminalUnavailable as exc:
                    print(f'[odessy] {exc}', file=sys.stderr, flush=True)
                    raise
            controller.interactions.handler = terminal_interaction
        jobs.event_sink = lambda event: controller.emit("job", event)
        attach_delegation_bridge(jobs, controller)
        return controller
    except BaseException:
        if controller is not None:
            try:
                await controller.close()
            except Exception:
                pass
        await resources.aclose()
        raise


class ScopedAgent:
    def __init__(self, agent, service, names, externals, audit=None, *, delegation_origin, sanitize):
        self.agent, self.service, self.names, self.externals = agent, service, names, externals
        self.audit = audit
        self._delegation_origin, self._sanitize = delegation_origin, sanitize
        parameters = inspect.signature(agent.run_turn).parameters
        self._accepts_any = any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values())
        self._accepted = frozenset(parameters)

    async def run_turn(self, *args, **kwargs):
        from odessy.tools.external_tools import external_tool_scope
        history = kwargs.get('context')
        if not self._accepts_any:
            kwargs = {key: value for key, value in kwargs.items() if key in self._accepted}
        from odessy.devices.photos import device_photo_scope
        with (collaboration_scope(self.service), model_tool_scope(self.names),
              external_tool_scope(self.externals), audit_scope(self.audit), device_photo_scope(),
              delegation_turn_scope(self._delegation_origin(), history, self._sanitize)):
            return await self.agent.run_turn(*args, **kwargs)


@asynccontextmanager
async def controller_runtime(**kwargs):
    controller = await create_controller(**kwargs)
    try:
        yield controller
    finally:
        await controller.close()


class ControllerAgent:
    """The existing voice loops retain their microphone and utterance lifecycle."""
    def __init__(self, controller, *, isolate_turn=False):
        self.controller = controller
        self.isolate_turn = isolate_turn

    async def run_turn(self, text, *, participant=None, **kwargs):
        if not self.isolate_turn:
            return await self._run_turn(text, participant=participant, **kwargs)
        # The microphone worker outlives individual controller turns. Stop cancels
        # the child turn without taking that persistent worker down with it.
        turn = asyncio.create_task(self._run_turn(text, participant=participant, **kwargs))
        try:
            return await asyncio.shield(turn)
        except asyncio.CancelledError:
            if turn.cancelled():
                return AgentTurnResult(log=[], final_text='Stopped. No further tools were dispatched.')
            turn.cancel()
            await asyncio.gather(turn, return_exceptions=True)
            raise

    async def _run_turn(self, text, *, participant=None, **kwargs):
        command = parse_session_command(text, {**self.controller.profiles, **self.controller.config.participants})
        if command is None and text.strip().lower().startswith('consult ') and ':' in text:
            # An explicit unknown profile must not fall through to normal inference.
            participant, text = text.strip()[8:].split(':', 1)
            participant, text = participant.strip(), text.strip()
            if not text:
                raise ValueError('An explicit consultation requires a question')
        if command and command["action"] == "switch_model":
            from odessy.models.usage import process_ledger
            process_ledger().start_turn()
            name = self.controller.select_model(command["profile"])
            return AgentTurnResult(log=[], final_text=f"Model profile selected: {name}. Applies to the next request.")
        if command and command["action"] == "consult":
            participant, text = command["participant"], command["question"]
        return await self.controller.run_turn(text, participant=participant, **kwargs)
