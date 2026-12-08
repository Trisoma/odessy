"""A recorded transcript of the tool-batch path in ``OdessyAgent._run_turn``.

The single-call path already has an exact event-list assertion
(``test_tool_rejection_loop.test_valid_call_is_unaffected``). The batch branch —
the largest block inside the turn loop — had none, so a refactor there could reorder
or drop log entries without any test noticing. These two cases pin what the loop
does today, measured from a run rather than written from memory.

What is pinned is the *observable* order: which events appear, in what order, and
what each call's observation says. Timings and metric values are not, because they
depend on the host.

A batch call now leaves the same audit entries a single call does — ``policy_denied``
when the screen refuses it, ``schema_validated`` once it passes argument validation,
and ``schema_rejected`` when it does not. One ordering difference remains and is
recorded as it is: the single path logs ``policy_allowed`` right after validation,
while a batch logs it later, when the scheduler prepares the call, so
``schema_validated`` comes first here. Moving that entry would change the order a
single call logs too, which is a separate decision.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odessy.authority.policy import OdessyPolicy
from odessy.runtime.agent_loop import ExecutionTarget, OdessyAgent
from odessy.runtime.types import FinalResponse, ToolBatch, ToolCall, ToolRequest
from odessy.tools.mcp_server import build_odessy_mcp_server


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Scripted:
    """Returns the given actions in order, and keeps what it was told."""

    def __init__(self, *actions: Any) -> None:
        self.actions = list(actions)
        self.observations: list[Any] = []

    def propose(self, user_text: str) -> Any:
        return self.actions.pop(0)

    def respond_to_observation(self, user_text: str, observation: Any) -> Any:
        self.observations.append(observation)
        return self.actions.pop(0)

    def respond_to_observations(self, user_text: str, observations: Any) -> Any:
        self.observations.extend(observations)
        return self.actions.pop(0)


def build_agent(workspace: Path, model: Scripted) -> OdessyAgent:
    return OdessyAgent(
        model=model,
        policy=OdessyPolicy(workspace_root=workspace),
        mcp_server=ExecutionTarget(build_odessy_mcp_server(workspace_root=workspace)),
    )


@pytest.mark.anyio
async def test_a_two_call_batch_emits_the_recorded_event_sequence(tmp_path: Path) -> None:
    batch = ToolBatch((
        ToolCall("a", ToolRequest("time.now")),
        ToolCall("b", ToolRequest("time.now")),
    ))
    model = Scripted(batch, FinalResponse("done"))

    response = await build_agent(tmp_path, model).run_turn("what time is it, twice")

    assert [entry.event for entry in response.log] == [
        "user_input",
        "schema_validated",
        "schema_validated",
        "model_tool_request",
        "policy_allowed",
        "model_tool_request",
        "policy_allowed",
        "mcp_tool_called",
        "tool_observation",
        "mcp_tool_called",
        "tool_observation",
        "model_final_response",
        "agent_turn_metrics",
    ]
    # Both results reach the model in one observation list, in call order.
    assert [observation.result.get("status", "ok") for observation in model.observations] == [
        "ok", "ok",
    ]
    assert response.final_text == "done"


@pytest.mark.anyio
async def test_a_refused_call_in_a_batch_does_not_stop_the_others(tmp_path: Path) -> None:
    """A refused read is reported to the model; its sibling still runs."""

    (tmp_path / ".env").write_text("API_TOKEN=hunter2\n", encoding="utf-8")
    batch = ToolBatch((
        ToolCall("a", ToolRequest("filesystem.read", {"path": ".env"})),
        ToolCall("b", ToolRequest("time.now")),
    ))
    model = Scripted(batch, FinalResponse("partly done"))

    response = await build_agent(tmp_path, model).run_turn("read env and tell the time")

    assert [entry.event for entry in response.log] == [
        "user_input",
        "policy_denied",
        "schema_validated",
        "model_tool_request",
        "policy_allowed",
        "tool_observation",
        "mcp_tool_called",
        "tool_observation",
        "model_final_response",
        "agent_turn_metrics",
    ]
    observations = {observation.call_id: observation.result for observation in model.observations}
    assert observations["a"]["status"] == "denied"
    assert "reason" in observations["a"]
    assert observations["b"].get("iso_time")
    assert response.final_text == "partly done"

    denied = next(entry for entry in response.log if entry.event == "policy_denied")
    assert denied.detail["name"] == "filesystem.read"
    assert (denied.detail["call_id"], denied.detail["batch_id"]) == ("a", "batch-1")
    validated = [entry for entry in response.log if entry.event == "schema_validated"]
    assert [entry.detail["name"] for entry in validated] == ["time.now"]
