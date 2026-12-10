"""Application-owned bridge between durable data and fresh live authority."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import threading
import shutil
import uuid
from pathlib import Path

from .agent_basics import BasicsDependencies, PreparedContext
from .access_modes import AccessModeService
from .access_mode_routes import register as register_access_modes
from .conversations import build_service, settle_after_restart
from .conversations.routes import register as register_conversations
from .conversations.lifecycle import ConversationRecorder
from .conversations.store import Conflict, NotFound, _check_int, default_store_path


class PersistentComposition:
    def __init__(self, app, find, factory, *, config_path=None):
        self.app, self.factory = app, factory
        self._undo_sync_locks: dict[str, threading.Lock] = {}
        self._undo_sync_locks_guard = threading.Lock()
        self.dependencies = BasicsDependencies(app.state.service_instance_id, find)
        path = Path(config_path).parent / 'conversations.sqlite3' if config_path else default_store_path()
        self.resume_allowed = lambda: True
        # 04 supplies the frozen ContextProvider; 06/07 mount its routes/capability.
        self.context_provider = None
        self.service = build_service(path=path, continuation=self.resume,
                                     settings=self.settings)
        with self.service.store.connection() as db:
            with db:
                db.execute('''CREATE TABLE IF NOT EXISTS conversation_workspace_bindings (
                    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
                    identity_json TEXT NOT NULL)''')
                db.execute("INSERT OR IGNORE INTO schema_extensions(name,version) VALUES ('conversation_workspace_binding',1)")
        self.modes = AccessModeService(self.dependencies, resolve_scope=self.scope)
        self.service.after_delete = self.close_conversation
        self.service.register_before_delete(self.guard_delete)
        app.state.conversations = self.service
        register_conversations(app, self.dependencies, service=self.service)
        register_access_modes(app, self.dependencies, service=self.modes)
        from .context.composition import build_wave2_services
        self.wave2 = build_wave2_services(
            store=self.service.store,
            resolve_conversation_owner=self.resolve_conversation_owner,
            resolve_context_workspace=self.resolve_context_workspace,
            resolve_project_workspace=self.resolve_project_workspace,
            read_context_file=self.read_context_file,
            session_conversation=lambda sid: self.dependencies.find_session(sid)._conversation_id,
            service_instance_id=self.dependencies.service_instance_id)
        self.context_provider = self.wave2.context
        from .context.harness_memory import HarnessMemoryInjector
        self.harness_memory = HarnessMemoryInjector(self.wave2.context)
        from .memory.extractor import TurnMemoryExtractor
        self.memory_extractor = TurnMemoryExtractor(self.wave2.memory)
        for registrar in self.wave2.registrars:
            registrar(app, self.dependencies)
        from .checkpoints.service import CheckpointService
        from .checkpoints.routes import register as register_checkpoints
        self.checkpoints = CheckpointService(
            inspector=app.state.workspace_inspector, request_grant=self.request_grant,
            state_dir=path.parent / 'checkpoints', mode_revision=self.mode_revision)
        register_checkpoints(app, self.dependencies, service=self.checkpoints)
        # Execution breakpoints and task-level undo share the conversation store and
        # the approved checkpoint owner. Breakpoints never authorize anything: file
        # rollback still goes through CheckpointService's broker.
        from .breakpoints import build_service as build_breakpoints
        from .breakpoints.routes import register as register_breakpoints
        self.breakpoints = build_breakpoints(
            self.service.store, checkpoints=self.checkpoints,
            request_grant=self.request_grant, check_owner=self.check_undo_owner,
            on_undo=self.sync_after_undo)
        register_breakpoints(app, self.dependencies, service=self.breakpoints)
        # Now that the breakpoint service exists, restart settlement can also record
        # interrupted breakpoints for work left open by a previous process.
        def _settle_breakpoint(cid, reason, details):
            try:
                self.breakpoints.record(
                    cid, kind='interrupted', session_id='restart',
                    agent_state=reason,
                    pending={'in_flight_tool_calls': list(details.get('tool_calls') or [])},
                    tool={'name': None, 'status': 'interrupted'} if details.get('tool_calls') else None,
                    cursor={}, resume={})
            except Exception:
                pass  # settlement observation is best-effort
        settle_after_restart(self.service.store, on_interrupt=_settle_breakpoint)
        self.terminals = None
        # Only an explicitly configured, package-owned resource closure may mount PTY.
        from odessy.tools.node_mcp import _node_tools_dir, _public_repo_root
        tools = _node_tools_dir(_public_repo_root())
        node = shutil.which('node')
        if tools and node:
            from .terminals.service import LocalTerminalService, TerminalError
            from .terminals.routes import register_local
            try:
                self.terminals = LocalTerminalService(
                    inspector=app.state.workspace_inspector, request_grant=self.request_grant,
                    node=node, module_root=Path(tools) / 'node_modules',
                    helper=Path(tools) / 'dist/src/agent_basics_terminal/helper.cjs',
                    mode_revision=self.mode_revision)
            except TerminalError:
                pass  # Missing packaged closure is an honest unsupported capability.
            if self.terminals is not None:
                register_local(app, self.dependencies, service=self.terminals)

        @app.get('/v1/agent-basics/capabilities')
        async def capabilities():
            return {'version': 1, 'service_instance_id': self.dependencies.service_instance_id,
                    'conversations': True, 'custom_continuation': True,
                    'harness_continuation': False, 'access_modes': True,
                    **self.wave2.capability_flags,
                    'terminal': self.terminals is not None, 'checkpoints': True,
                    'breakpoints': True, 'undo': True}

    def mode_revision(self, sid):
        return self.modes.snapshot(sid)['revision']

    async def request_grant(self, sid, plan):
        """Direct UI effects use live policy/hooks and the existing exact broker."""
        from odessy.runtime.types import ToolRequest
        from odessy.runtime.hooks import load_hooks, screen_request
        from odessy.execution.escalation import EscalationError
        controller = self.dependencies.find_session(sid)
        binding = self.app.state.workspace_inspector.binding(sid)
        identity, revision = binding.identity(), self.mode_revision(sid)
        if controller.engine != 'legacy':
            return False
        action = plan.get('action')
        if action == 'terminal.create':
            # A shell grant cannot be scoped to a safe-looking individual command.
            command = os.environ.get('COMSPEC', 'cmd.exe') if os.name == 'nt' else '/bin/sh'
            requests = [ToolRequest('terminal.run', {
                'command': command, 'cwd': str(binding.root_path),
                'sandbox_permissions': 'danger-full-access',
                'justification': plan['disclosure']})]
        elif action == 'checkpoint.create':
            requests = [ToolRequest('filesystem.list', {'path': '.'})]
        elif action == 'checkpoint.restore':
            requests = [ToolRequest('filesystem.write', item) for item in
                        await asyncio.to_thread(self.checkpoints.restore_policy_requests, sid, plan['checkpoint_id'])]
        else:
            return False
        hooks = load_hooks(binding.root_path)
        for request in requests:
            decision = binding.policy.evaluate(request)
            screened = await screen_request(hooks, request, decision)
            if screened.action == 'deny':
                return False
            if action == 'terminal.create':
                try:
                    binding.policy.preflight_execution_mode(request, screened)
                except EscalationError:
                    return False
        approved = await controller.confirm_action({
            **plan, 'operation': action, 'execution_target': 'local',
            'workspace_id': binding.workspace_id,
            'risk': 'high',
            'scopes': ['sandbox_escalation'] if action == 'terminal.create' else ['authorization'],
            'authoritative_prompt': (plan.get('disclosure') or
                f"Approve {action} for this exact workspace and reviewed content?"),
            'service_instance_id': self.dependencies.service_instance_id,
            'mode_revision': revision})
        self.app.state.workspace_inspector.binding(sid, binding)
        if not (approved is True and not controller._closed
                and self.dependencies.find_session(sid) is controller
                and binding.identity() == identity and self.mode_revision(sid) == revision):
            return False
        # Hook configuration and policy can change while a human reviews a grant.
        hooks = load_hooks(binding.root_path)
        for request in requests:
            screened = await screen_request(hooks, request, binding.policy.evaluate(request))
            if screened.action == 'deny':
                return False
            if action == 'terminal.create':
                try:
                    binding.policy.preflight_execution_mode(request, screened)
                except EscalationError:
                    return False
        return True

    async def close_session(self, sid):
        if self.terminals is not None:
            await self.terminals.close_session(sid)

    def guard_delete(self, cid):
        if any(c.running for c in tuple(self.app.state.sessions.values())
               if getattr(c, '_conversation_id', None) == cid):
            raise Conflict('Stop the live turn before deleting its conversation')

    async def close_conversation(self, cid):
        # SQLite cascades conversation-derived summaries/usage/search records.
        # Project memory/documents and workspace checkpoints have separate owners.
        for sid, controller in tuple(self.app.state.sessions.items()):
            if getattr(controller, '_conversation_id', None) == cid:
                await controller.close()
                self.app.state.sessions.pop(sid, None)

    def settings(self):
        from odessy.runtime_backends.selection import resolve_selection
        return {'engine': resolve_selection().engine, 'profile': 'current'}

    def scope(self, sid, controller):
        try:
            if controller._closed:
                return None
            binding = self.app.state.workspace_inspector.binding(sid)
            return {'workspace_id': binding.workspace_id, 'target_id': 'local'}
        except Exception:
            return None

    def attach(self, controller, cid=None):
        record = getattr(controller, 'record', None)
        if cid is None and record is not None and record.get('conversation_id'):
            cid = record['conversation_id']
            self.service.store.get(cid)
            self.check_workspace(controller, cid)
        if cid is None:
            workspace_identity = self.workspace_identity(controller)
            with self.service.store.connection() as db:
                project = db.execute('SELECT p.* FROM projects p JOIN conversations c ON c.project_id=p.id '
                                     'JOIN conversation_workspace_bindings b ON b.conversation_id=c.id '
                                     'WHERE b.identity_json=? ORDER BY c.created_at LIMIT 1',
                                     (workspace_identity,)).fetchone()
            if project is None:
                project = self.service.store.create_project('Workspace')
            cid = uuid.uuid4().hex
            self.service.store.create(conversation_id=cid, project_id=project['id'],
                                      engine=controller.engine,
                                      profile=controller.selected_profile, title='New chat')
            with self.service.store.connection() as db:
                with db:
                    db.execute('INSERT INTO conversation_workspace_bindings VALUES (?,?)',
                               (cid, workspace_identity))
        if record is not None:
            record['conversation_id'] = cid
            controller._persist()
        controller._conversation_id = cid
        def _on_turn_settled(user_text, assistant_text, controller=controller):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            tasks = getattr(controller, '_background_memory_tasks', None)
            if tasks is None:
                tasks = set()
                controller._background_memory_tasks = tasks
            task = loop.create_task(
                self.extract_turn_memory(controller, user_text, assistant_text))
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        controller._conversation_recorder = ConversationRecorder(
            self.service, cid, session_id=controller.id, on_settle=_on_turn_settled)
        # Execution breakpoints are attached per live session. The context callback
        # supplies turn/tool/workspace facts from the controller without coupling the
        # runtime loop to this module; a store failure is swallowed by the hook.
        from .breakpoints import BreakpointHook
        def _bp_context(controller=controller):
            record = getattr(controller, 'record', None) or {}
            runtime = record.get('runtime') or {}
            first_seq, last_seq = self.service.store.sequence_bounds(cid)
            return {
                'turn_id': controller._conversation_recorder.turn_id or '',
                'last_sequence': last_seq,
                'first_sequence': first_seq,
                'workspace_identity': str(runtime.get('workspace') or ''),

            }
        controller._breakpoint_hook = BreakpointHook(
            self.breakpoints, conversation_id=cid, session_id=controller.id,
            get_context=_bp_context,
            snapshot_fn=lambda reason, sid=controller.id: self.checkpoints.auto_snapshot(sid, reason))
        controller._access_modes = self.modes
        controller._basics_service_instance = self.dependencies.service_instance_id
        controller._basics_composition = self
        from odessy.collaboration.brief import memory_brief_provider

        def delegation_project():
            if getattr(controller, "_closed", False) or controller._conversation_id != cid:
                raise Conflict("Delegation context owner changed")
            self.check_workspace(controller, cid)
            return self.service.store.get(cid)["project_id"]

        controller._delegation_brief = memory_brief_provider(
            self.wave2.memory, delegation_project)
        if getattr(controller, 'engine', 'legacy') != 'legacy':
            from .context.harness_memory import wrap_harness_runtime
            wrap_harness_runtime(getattr(controller, 'runtime', None), self.harness_memory, cid)
        return controller

    @staticmethod
    def workspace_identity(controller):
        """Trusted configuration identity only; this never restores a grant."""
        factory = getattr(controller, '_workspace_policy_factory', None)
        if factory is None:
            if getattr(controller, '_workspace_root', None) is not None:
                raise Conflict('Configured workspace has no trusted policy owner')
            return 'null'  # Explicitly workspace-free; cannot later acquire a root.
        root = factory().authority.workspace_root.resolve(strict=True)
        info = root.stat()
        return json.dumps([os.path.normcase(str(root)), info.st_dev, info.st_ino])

    def check_workspace(self, controller, cid):
        with self.service.store.connection() as db:
            row = db.execute('SELECT identity_json FROM conversation_workspace_bindings WHERE conversation_id=?',
                             (cid,)).fetchone()
        if row is None or row[0] != self.workspace_identity(controller):
            raise Conflict('Saved workspace binding is missing or changed; history remains read-only')

    def resolve_context_scope(self, session_id, conversation_id):
        """04 must call this at preparation and again before returning indexed data."""
        controller = self.dependencies.find_session(session_id)
        if controller._closed or getattr(controller, '_conversation_id', None) != conversation_id:
            raise Conflict('Context owner changed')
        self.check_workspace(controller, conversation_id)
        binding = self.app.state.workspace_inspector.binding(session_id)
        return binding  # Revalidates live resources, local grants and policy; not project metadata.

    def bind_workspace(self, cid, *, session_id, service_instance_id, expected_revision):
        """Explicit identity adoption; no grants and no reassignment of known roots."""
        expected_revision = _check_int(expected_revision, 'expected_revision')
        if service_instance_id != self.dependencies.service_instance_id:
            raise Conflict('Service changed; reload workspace selection')
        controller = self.dependencies.find_session(session_id)
        binding = self.app.state.workspace_inspector.binding(session_id)
        identity = self.workspace_identity(controller)
        def write(db):
            row = db.execute('SELECT * FROM conversations WHERE id=?', (cid,)).fetchone()
            if row is None:
                raise NotFound('Conversation not found')
            if row['revision'] != expected_revision:
                raise Conflict('Conversation changed; reload before binding')
            if db.execute('SELECT 1 FROM conversation_workspace_bindings WHERE conversation_id=?',
                          (cid,)).fetchone():
                raise Conflict('Conversation already has a binding; it cannot be reassigned')
            if row['engine'] != controller.engine or controller.engine != 'legacy':
                raise Conflict('Workspace binding requires the same supported engine')
            profile = row['profile']
            empty = db.execute('SELECT 1 FROM conversation_events WHERE conversation_id=? LIMIT 1',
                               (cid,)).fetchone() is None
            if empty and profile == 'current':
                profile = controller.selected_profile
            if profile not in controller.profiles:
                raise Conflict('Saved model profile unavailable; no fallback was used')
            self.app.state.workspace_inspector.binding(session_id, binding)
            db.execute('INSERT INTO conversation_workspace_bindings VALUES (?,?)', (cid, identity))
            db.execute('UPDATE conversations SET revision=revision+1,profile=? WHERE id=?', (profile, cid))
        self.service.store._write('bind_workspace', write)
        return self.service.get(cid)

    def _undo_sync_lock(self, cid):
        guard = getattr(self, '_undo_sync_locks_guard', None)
        if guard is None:
            guard = threading.Lock()
            self._undo_sync_locks_guard = guard
            self._undo_sync_locks = {}
        with guard:
            return self._undo_sync_locks.setdefault(cid, threading.Lock())

    def sync_after_undo(self, cid, undo_payload):
        """Invalidate stale context summaries and rebuild live session memory after undo.

        Summary invalidation and live-memory rebuild run independently so a failure
        in summary cleanup never leaves undone turns in live session memory. A
        per-conversation lock serializes projection loading and memory replacement.
        """
        start_seq = undo_payload.get('invalidates_from_sequence', 0)
        if not isinstance(start_seq, bool) and isinstance(start_seq, int) and start_seq >= 0:
            try:
                self.wave2.context.invalidate_summaries_from(cid, start_seq)
            except Exception:
                logging.getLogger(__name__).warning(
                    'Failed to invalidate context summaries after undo for %s', cid, exc_info=True)
        with self._undo_sync_lock(cid):
            resumed = self.service.store.prepare_resume(cid)
            for controller in tuple(self.app.state.sessions.values()):
                if not controller._closed and getattr(controller, '_conversation_id', None) == cid:
                    controller.memory.clear()
                    for turn in resumed['turns']:
                        controller.memory.add(turn['user'], turn['assistant'])

    def check_undo_owner(self, cid, sid):
        owners = tuple(value for value in self.app.state.sessions.copy().values()
                       if not value._closed and getattr(value, '_conversation_id', None) == cid)
        if sid is not None and (len(owners) != 1 or owners[0].id != sid):
            raise Conflict('Session does not own this conversation')
        if any(owner.running or getattr(owner._conversation_recorder, 'turn_id', None)
               for owner in owners):
            raise Conflict('Wait for the active turn before undoing')

    def resolve_conversation_owner(self, cid):
        owners = [value for value in self.app.state.sessions.values()
                  if not value._closed and getattr(value, '_conversation_id', None) == cid]
        if len(owners) != 1:
            raise Conflict('Context requires exactly one live conversation owner')
        controller = owners[0]
        self.check_workspace(controller, cid)
        return controller

    def resolve_context_workspace(self, cid):
        owner = self.resolve_conversation_owner(cid)
        return self.resolve_context_scope(owner.id, cid)

    def resolve_project_workspace(self, project_id, session_id, service_instance_id=None):
        if service_instance_id is not None and service_instance_id != self.dependencies.service_instance_id:
            raise Conflict('Context service changed')
        controller = self.dependencies.find_session(session_id)
        cid = getattr(controller, '_conversation_id', None)
        if cid is None or self.service.store.get(cid)['project_id'] != project_id:
            raise Conflict('Project is not bound to this live conversation')
        return self.resolve_context_scope(session_id, cid)

    async def read_context_file(self, cid, path):
        owner = self.resolve_conversation_owner(cid)
        previous = self.resolve_context_workspace(cid)
        value = await self.app.state.workspace_inspector.file(owner.id, path)
        if self.resolve_context_workspace(cid).identity() != previous.identity():
            raise Conflict('Context source authority changed')
        return value

    def prepare_context(self, controller, query, *, prepared=None):
        if self.dependencies.find_session(controller.id) is not controller or controller._closed:
            raise Conflict('Context session is no longer live')
        self.check_workspace(controller, controller._conversation_id)
        binding = None
        if getattr(controller, '_workspace_policy_factory', None) is not None:
            binding = self.resolve_context_scope(controller.id, controller._conversation_id)
        if prepared is None:
            prepared = self.context_provider.prepare(controller._conversation_id, query=query, max_chars=24000)
        if not isinstance(prepared, PreparedContext):
            raise Conflict('Context provider returned an invalid prepared context')
        if prepared.conversation_id != controller._conversation_id:
            raise Conflict('Prepared context belongs to another conversation')
        self.check_workspace(controller, controller._conversation_id)
        if binding is not None:
            current = self.resolve_context_scope(controller.id, controller._conversation_id)
            if current.identity() != binding.identity():
                raise Conflict('Context workspace authority changed during preparation')
        elif prepared.citations:
            raise Conflict('Retrieved workspace context requires a live authorized workspace')
        try:
            from .context.render import history
            turns, _ = history(prepared)
            pieces = [text for turn in turns for text in (turn.user, turn.assistant) if text]
            if any(not isinstance(piece, str) for piece in pieces) or sum(map(len, pieces)) > 24000:
                raise ValueError('Context budget exceeded')
        except (KeyError, TypeError, AttributeError, ValueError):
            raise Conflict('Prepared context is malformed or exceeds the 24000 character budget') from None
        return prepared

    async def resume(self, prepared):
        row = prepared['conversation']
        self.resume_allowed()
        for live in self.app.state.sessions.values():
            if getattr(live, '_conversation_id', None) == row['id']:
                if live.running:
                    raise Conflict('Conversation already has a running session')
                self.check_workspace(live, row['id'])
                return {'session_id': live.id, 'unfinished': [], 'open_user': None}
        controller = self.factory()
        if inspect.isawaitable(controller):
            controller = await controller
        try:
            self.resume_allowed()
            self.check_workspace(controller, row['id'])
            if controller.engine != row['engine'] or row['profile'] not in controller.profiles:
                raise Conflict('Saved engine or model profile is unavailable; no fallback was used')
            await controller.select_model_async(row['profile'])
            self.resume_allowed()
            self.check_workspace(controller, row['id'])
            for turn in prepared['turns']:
                controller.memory.add(turn['user'], turn['assistant'])
            controller._workspace_inspector = self.app.state.workspace_inspector
            controller._last_confident_language = prepared.get('last_confident_language')
            self.attach(controller, row['id'])
            self.app.state.sessions[controller.id] = controller
            # Report the resume projection's honest loose ends to the API
            # caller. These are NOT injected into model memory (that would
            # fabricate history); they tell the UI what was left unfinished.
            return {'session_id': controller.id,
                    'unfinished': prepared.get('unfinished') or [],
                    'open_user': prepared.get('open_user')}
        except BaseException:
            await controller.close()
            raise

    async def extract_turn_memory(self, controller, user_text, assistant_text=''):
        """Best-effort post-turn memory candidate extraction with SSE notification."""
        extractor = getattr(self, 'memory_extractor', None)
        if extractor is None:
            return []
        from .memory.extractor import extract_and_emit_turn_memory
        return await extract_and_emit_turn_memory(
            extractor, self.service.store, controller, user_text, assistant_text)
