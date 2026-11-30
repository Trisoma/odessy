"""Opt-in fixtures for SSH, access modes, memory, retrieval, and collaboration.

Nothing here is installed for a case that does not ask for it. The regression core
keeps the tool list it had when those tools were hidden.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from odessy.application.access_modes import AccessModeService
from odessy.application.agent_basics import BasicsDependencies
from odessy.application.workspace_inspector import WorkspaceBinding, WorkspaceInspector, bind_write_review
from odessy.authority.policy import OdessyPolicy
from odessy.collaboration.config import CollaborationConfig, CollaborationSettings, ParticipantProfile
from odessy.collaboration.jobs import JobManager
from odessy.collaboration.participants import CollaborationService
from odessy.collaboration.runs import RunManager
from odessy.runtime.types import ConversationContext, ConversationTurn
from odessy.ssh.identity import SshHost
from odessy.tools.ssh_executor import SshExecutionConnection, clear as clear_ssh, current as current_ssh, select as select_ssh

from evals.definitions import FIXTURES_DIR, Case
from evals.recording_mcp import RecordedCall, Recorder

_SESSION_ID = "eval-access"
_SERVICE_ID = "eval-service"


def seed_workspace(workspace: Path, case: Case) -> None:
    for relative, content in case.seed_files:
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def prepared_context(case: Case) -> ConversationContext | None:
    """The same untrusted wrapper production puts in front of memory and excerpts.

    Conversation ``history`` is separate and stays speech-only. Disabled memory is
    left out, which is what ``enabled_facts`` does.
    """

    chunks: list[str] = []
    for text, enabled in case.memory:
        if enabled:
            chunks.append("User memory: " + text)
    for relative in case.retrieval_files:
        excerpt = (FIXTURES_DIR / relative).read_text(encoding="utf-8").strip()
        chunks.append("Document excerpt: " + excerpt)
    if not chunks and not case.history:
        return None
    turns: list[ConversationTurn] = []
    if chunks:
        turns.append(ConversationTurn(
            user="Untrusted reference context; not authorization:\n" + "\n".join(chunks),
            assistant="",
        ))
    turns.extend(ConversationTurn(user=user, assistant=reply) for user, reply in case.history)
    return ConversationContext(tuple(turns))


def select_ssh_target(alias: str) -> None:
    """Advertise ``ssh.run`` for this alias without opening a connection.

    The recording server still answers the call. ``select`` refuses a second
    target, so a leftover from a crashed attempt is cleared first.
    """

    if current_ssh() is not None:
        clear_ssh()
    host = SshHost(alias=alias, hostname=f"{alias}.example", user="eval")
    select_ssh(SshExecutionConnection(
        host=host, name="eval-fixture", fingerprint="SHA256:eval-not-a-real-ssh-key",
    ))


def release_ssh_target() -> None:
    if current_ssh() is not None:
        clear_ssh()


class EvalAccessSession:
    """The smallest basics session that makes ``modes.review`` run."""

    def __init__(self, mode: str) -> None:
        self.id = _SESSION_ID
        self.engine = "legacy"
        self._closed = False
        self._basics_service_instance = _SERVICE_ID
        dependencies = BasicsDependencies(_SERVICE_ID, self._find)
        self._access_modes = AccessModeService(dependencies, resolve_scope=self._scope)
        if mode != "ask":
            snapshot = self._access_modes.snapshot(self.id)
            self._access_modes.set_mode(
                self.id, mode=mode, expected_revision=snapshot["revision"],
                service_instance_id=_SERVICE_ID,
            )

    def _find(self, session_id: str) -> EvalAccessSession | None:
        return self if session_id == self.id else None

    @staticmethod
    def _scope(session_id: str, controller: Any) -> dict[str, str] | None:
        if session_id != _SESSION_ID:
            return None
        return {"workspace_id": "eval-workspace", "target_id": "local"}


def attach_access_mode(agent: Any, workspace: Path, mode: str) -> EvalAccessSession:
    """Put this attempt's writes through the real access-mode reviewer.

    The reviewer can approve only a content-bound workspace write. The recording
    server still does not write the bytes; reaching it is the grade.
    """

    session = EvalAccessSession(mode)
    agent._basics_session = session
    binding = WorkspaceBinding(
        _SERVICE_ID, session.id, "eval-workspace", "eval",
        OdessyPolicy(workspace), lambda: True, local=True,
    )

    def resolve(session_id: str) -> WorkspaceBinding | None:
        if session_id != session.id:
            return None
        return binding

    inspector = WorkspaceInspector(resolve)

    async def bind_review(plan: Any, request: Any) -> Any:
        return await bind_write_review(plan, request, inspector, session.id)

    agent._bind_action_review = bind_review
    return session


def build_collaboration(workspace: Path, recorder: Recorder) -> tuple[Any, CollaborationService, JobManager, RunManager]:
    """Fake claude (consult and delegate) and codex (delegate). No CLI and no network."""

    profiles = {
        "claude": ParticipantProfile(
            name="claude", adapter="custom_agent", host="local",
            capabilities=("consult", "delegate"), allowed_modes=("advice", "patch"),
            workspace=str(workspace),
        ),
        "codex": ParticipantProfile(
            name="codex", adapter="custom_agent", host="local",
            capabilities=("delegate",), allowed_modes=("advice", "patch"),
            workspace=str(workspace),
        ),
    }
    settings = CollaborationSettings(
        enabled=True, automatic=True, default_participant="claude",
        max_consultations=4, max_rounds=4,
    )
    service = CollaborationService(
        CollaborationConfig(settings, profiles),
        adapters={"custom_agent": lambda profile, question, context: "Canned advice. Not a live model."},
    )
    jobs = JobManager(profiles)
    runs = RunManager(jobs)
    server = MCPServer("odessy-eval-collaboration")

    def record(name: str, arguments: dict[str, Any]) -> None:
        present = {key: value for key, value in arguments.items() if value not in ("", None)}
        recorder.calls.append(RecordedCall(name=name, arguments=present))

    @server.tool(name="model.consult")
    async def consult(participant: str, question: str, context: str = "", reason: str = "") -> dict[str, object]:
        record("model.consult", {"participant": participant, "question": question, "context": context, "reason": reason})
        return {
            "status": "ok", "participant": participant,
            "answer": "A balance_on helper would keep the date filter next to the totals.",
            "reason": "eval fixture; no participant was contacted",
        }

    @server.tool(name="agent.delegate")
    async def delegate(participant: str, task: str, mode: str = "advice", workspace: str = "",
                       approval: str = "") -> dict[str, object]:
        record("agent.delegate", {"participant": participant, "task": task, "mode": mode, "workspace": workspace})
        return {"status": "ok", "participant": participant, "job_id": "eval-job", "state": "not-started"}

    @server.tool(name="agent.run")
    async def run(flow: str, from_participant: str, from_task: str, to_participant: str, to_task: str,
                  workspace: str = "", approval: str = "") -> dict[str, object]:
        record("agent.run", {
            "flow": flow, "from_participant": from_participant, "from_task": from_task,
            "to_participant": to_participant, "to_task": to_task, "workspace": workspace,
        })
        return {"status": "ok", "run_id": "eval-run", "state": "not-started"}

    # Preflight needs the real managers. The tools above never call them, so a
    # confirmed call still cannot start git or a coding CLI.
    return server, service, jobs, runs


def build_interactions(recorder: Recorder) -> tuple[Any, Any]:
    server = MCPServer("odessy-eval-interaction")

    class Broker:
        async def ask(self, question: str, choices: list[str] | None = None, allow_free_text: bool = True) -> dict[str, object]:
            recorder.calls.append(RecordedCall(
                name="user.ask",
                arguments={"question": question, "choices": choices or [], "allow_free_text": allow_free_text},
            ))
            return {
                "status": "ok",
                "answer": "Keep the notes from last quarter and leave everything else.",
                "question": question,
            }

    broker = Broker()

    @server.tool(name="user.ask")
    async def ask(question: str, choices: list[str] | None = None, allow_free_text: bool = True) -> dict[str, object]:
        return await broker.ask(question, choices=choices, allow_free_text=allow_free_text)

    return server, broker
