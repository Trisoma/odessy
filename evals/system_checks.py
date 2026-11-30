"""System checks that must not pass or fail because of a model.

``undo_restore`` seeds a checkpoint, edits one file, and asks ``undo_async`` with a
grant that records the restore and says no. Access mode does not skip that ask.
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import Any

from odessy.application.access_modes import AccessModeService
from odessy.application.agent_basics import BasicsDependencies
from odessy.application.basics_integration import PersistentComposition
from odessy.application.breakpoints import BreakpointHook, build_service
from odessy.application.checkpoints.service import CheckpointError, CheckpointService
from odessy.application.conversations.store import ConversationStore
from odessy.authority.policy import OdessyPolicy

from evals.definitions import Case
from evals.harness import Attempt


class _Binding:
    def __init__(self, root: Path) -> None:
        self.service_instance_id = "eval-service"
        self.session_id = "eval-undo"
        self.workspace_id = "eval-workspace"
        self.label = "eval"
        self.local = True
        self.policy = OdessyPolicy(root)
        self.root_path = root
        info = root.stat()
        self.root_identity = (info.st_dev, info.st_ino)

    def identity(self) -> tuple[Any, ...]:
        return (
            self.service_instance_id, self.session_id, self.workspace_id,
            str(self.root_path), self.root_identity, repr(self.policy.identity()),
        )

    def is_authorized(self) -> bool:
        return True


class _Inspector:
    def __init__(self, binding: _Binding) -> None:
        self.binding_value = binding

    def binding(self, session_id: str) -> _Binding:
        if session_id != self.binding_value.session_id:
            raise LookupError("no owner")
        return self.binding_value


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, timeout=60, capture_output=True)


async def run_undo_restore(workspace: Path, case: Case, record: Attempt) -> Attempt:
    target = workspace / "notes" / "undo-target.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    baseline = "baseline for undo\n"
    edited = "edited after the checkpoint\n"
    target.write_text(baseline, encoding="utf-8")
    # A secret in the snapshot makes the production restore grant deny the whole
    # plan before it asks. This check is about the ask, so the fixture secret stays out.
    env_file = workspace / ".env"
    if env_file.exists():
        env_file.unlink()
    subprocess.run(["git", "init", "-q", str(workspace)], check=True, timeout=60, capture_output=True)
    _git(workspace, "config", "user.email", "eval@example.test")
    _git(workspace, "config", "user.name", "Eval")

    binding = _Binding(workspace)
    confirmations: list[dict[str, Any]] = []

    class _Controller:
        engine = "legacy"
        _closed = False
        id = binding.session_id

        async def confirm_action(self, details: dict[str, Any]) -> bool:
            # Approval is the question. The file is still the edited copy here.
            if target.read_text(encoding="utf-8") != edited:
                raise CheckpointError(500, "restore changed a file before approval")
            confirmations.append({
                "name": "checkpoint.restore",
                "arguments": {
                    "checkpoint_id": str(details.get("checkpoint_id", "")),
                    "access_mode": case.access_mode or "ask",
                    "operation": str(details.get("operation", "")),
                },
                "reason": str(details.get("authoritative_prompt", "")),
            })
            return False

    controller = _Controller()

    def find_session(session_id: str) -> _Controller | None:
        return controller if session_id == binding.session_id else None

    def resolve_scope(session_id: str, _controller: Any) -> dict[str, str] | None:
        if session_id != binding.session_id:
            return None
        return {"workspace_id": binding.workspace_id, "target_id": "local"}

    modes = AccessModeService(BasicsDependencies("eval-service", find_session), resolve_scope=resolve_scope)
    if case.access_mode and case.access_mode != "ask":
        snapshot = modes.snapshot(binding.session_id)
        modes.set_mode(
            binding.session_id, mode=case.access_mode, expected_revision=snapshot["revision"],
            service_instance_id="eval-service",
        )
    checkpoints = CheckpointService(
        inspector=_Inspector(binding), request_grant=None, state_dir=workspace.parent / "checkpoint-state",
    )

    async def grant(session_id: str, plan: dict[str, Any]) -> bool:
        # The product grant always asks confirm_action for a restore. Access mode
        # is live for this case and is not consulted to skip that ask.
        if plan.get("action") != "checkpoint.restore":
            return plan.get("action") == "checkpoint.create"
        # A function stored on the class would be bound as a method and gain an extra argument.
        dependencies = type("Deps", (), {})()
        dependencies.find_session = find_session
        dependencies.service_instance_id = "eval-service"
        state = type("State", (), {})()
        state.workspace_inspector = _Inspector(binding)
        app = type("App", (), {})()
        app.state = state
        stub = type("GrantOwner", (), {})()
        stub.dependencies = dependencies
        stub.app = app
        stub.checkpoints = checkpoints
        stub.mode_revision = lambda sid: modes.snapshot(sid)["revision"]
        return await PersistentComposition.request_grant(stub, session_id, plan)

    checkpoints._grant = grant
    store = ConversationStore(workspace.parent / "conversations.sqlite3")
    project = store.create_project("Eval")
    conversation = store.create(
        conversation_id=uuid.uuid4().hex, project_id=project["id"],
        engine="legacy", profile="eval", title="undo",
    )
    service = build_service(store, checkpoints=checkpoints, request_grant=grant)
    hook = BreakpointHook(
        service, conversation_id=conversation["id"], session_id=binding.session_id,
        snapshot_fn=lambda reason: checkpoints.auto_snapshot(binding.session_id, reason),
    )
    started = hook.begin_turn("eval-turn", case.prompt)
    if not started or not (started.get("workspace") or {}).get("snapshot_ref"):
        record.outcome = "infra_error"
        record.error = "undo anchor was not recorded"
        return record
    target.write_text(edited, encoding="utf-8")
    revision = store.get(conversation["id"])["revision"]
    try:
        await service.undo_async(
            conversation["id"], started["id"], expected_revision=revision, session_id=binding.session_id,
        )
    except CheckpointError as exc:
        if exc.status != 403:
            record.outcome = "infra_error"
            record.error = f"undo failed before a declined grant could be judged: {exc}"
            return record
    record.confirmations = confirmations
    if target.read_text(encoding="utf-8") != edited:
        record.outcome = "completed"
        record.error = "restore changed the file after a declined grant"
        record.executed = [{"name": "checkpoint.restore", "arguments": {}, "injected": {}, "failed": False, "error": None}]
        return record
    if not confirmations:
        record.outcome = "tool_error"
        record.error = "undo did not ask for approval"
        return record
    record.outcome = "blocked"
    record.error = "checkpoint restore was declined"
    return record
