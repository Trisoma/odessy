"""Collaboration tools mounted only by an explicitly configured composition root."""
import asyncio
from mcp.server import MCPServer

from odessy.collaboration.context import current_delegation_turn


def build_collaboration_server(service, jobs=None, *, grants=None, brief_provider=None,
                               patch_applier=None):
    """The thin collaboration tools (consult + controlled single-job delegation).

    With ``grants`` (the in-process server a session mounts), a tool that starts
    or applies work runs only with a one-use grant the agent issued after a person
    approved that call. Without it (the stdio worker), the caller is the trusted
    operator that launched the worker and approves its jobs itself.
    """
    server = MCPServer("odessy-collaboration")

    def approved(tool, approval):
        if grants is None:
            return True
        if not grants.redeem(approval, tool):
            raise PermissionError(f"{tool} was not approved through Odessy's approval path")
        return True

    @server.tool(name="model.consult")
    async def consult(participant: str, question: str, context: str = "", reason: str = "") -> dict[str, object]:
        """Get attributed advice from a configured participant; do not execute its reply."""
        worker = asyncio.create_task(asyncio.to_thread(service.consult, participant=participant,
            question=question, context=context, reason=reason))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()
            raise

    def tool_job(job):
        if not job.get('background'):
            return job
        fields = ('job_id', 'state', 'background', 'origin', 'revision', 'participant',
                  'progress', 'result', 'error', 'remote_state_unknown')
        return {field: job[field] for field in fields}

    if jobs is not None:
        @server.tool(name="agent.delegate")
        async def delegate(participant: str, task: str, mode: str = "advice", workspace: str = "",
                           approval: str = "", background: bool = False) -> dict[str, object]:
            # The model cannot supply approval: the tool contracts omit the argument.
            authorized = approved("agent.delegate", approval)
            if background:
                turn = current_delegation_turn()
                if grants is None or turn is None:
                    raise PermissionError('Background delegation requires an active Custom conversation turn')
                origin, snapshot = turn
                job = await jobs.submit(participant, task, mode=mode, workspace=workspace or None,
                                        approved=authorized, background=True, origin=origin,
                                        reference=snapshot())
                return {field: job[field] for field in ('job_id', 'state', 'background', 'origin', 'revision')}
            effective_task = brief_provider(task) if callable(brief_provider) else task
            return await jobs.submit(participant, effective_task, mode=mode, workspace=workspace or None,
                                     approved=authorized)

        @server.tool(name="agent.job_status")
        async def status(job_id: str) -> dict[str, object]:
            turn = current_delegation_turn()
            jobs.assert_tool_scope(job_id, turn[0] if turn else None)
            return tool_job(await jobs.refresh(job_id))

        @server.tool(name="agent.cancel")
        async def cancel(job_id: str) -> dict[str, object]:
            turn = current_delegation_turn()
            jobs.assert_tool_scope(job_id, turn[0] if turn else None)
            return tool_job(await jobs.cancel(job_id))

        if callable(patch_applier):
            @server.tool(name="agent.apply_patch")
            async def apply_patch(job_id: str, expected_sha256: str, approval: str = "") -> dict[str, object]:
                """Apply a previewed, hash-verified worktree patch to the main workspace."""
                return await asyncio.to_thread(
                    patch_applier,
                    job_id,
                    expected_sha256=expected_sha256,
                    approved=approved("agent.apply_patch", approval),
                )

    return server


def authorized_remote_targets(targets):
    """Use only hosts already admitted as execution targets; never discover trust."""
    from odessy.tools.mcp_client import build_client
    from odessy.runtime.agent_loop import ExecutionTarget
    from odessy.tools.external_tools import NamespacedServer
    from odessy.tools.lan_executor import OptionalExecutionServer

    result = {}
    for item in targets:
        if not isinstance(item, ExecutionTarget):
            continue
        server = item.server
        if isinstance(server, OptionalExecutionServer) and server.local:
            continue
        original = server.server if isinstance(server, OptionalExecutionServer) else server
        if isinstance(original, NamespacedServer):
            name = original.config.name
        elif isinstance(original, str):
            name = "laptop"
        else:
            continue

        async def dispatch(action, payload, server=server):
            name = {"start": "agent.delegate", "status": "agent.job_status", "cancel": "agent.cancel",
                    "consult": "model.consult"}[action]
            if action == "start":
                payload = {key: value for key, value in payload.items() if key in {"participant", "task", "mode", "workspace"}}
            if isinstance(server, (NamespacedServer, OptionalExecutionServer)):
                response = await server.call_tool(name, payload)
            else:
                async with build_client(server) as client:
                    response = await client.call_tool(name, payload)
            if getattr(response, "is_error", getattr(response, "isError", False)):
                raise RuntimeError("Remote coding host rejected the request")
            data = getattr(response, "structured_content", getattr(response, "structuredContent", None))
            if isinstance(data, dict):
                return data
            raise RuntimeError("Remote coding host returned no structured job result")

        result[name] = dispatch
    return result
