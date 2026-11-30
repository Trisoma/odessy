"""TurnContext owns turn-scoped state without changing what the agent reads."""

from __future__ import annotations

import asyncio

from odessy.authority.policy import OdessyPolicy
from odessy.runtime.agent_loop import OdessyAgent
from odessy.runtime.hook_rules import TurnState
from odessy.runtime.turn_state import TurnContext
from odessy.runtime.types import FinalResponse


def test_start_creates_a_fresh_identity_and_empty_state() -> None:
    stop = asyncio.Event()
    first = TurnContext.start("first question", stop)
    second = TurnContext.start("second question")

    assert first.turn_id and second.turn_id
    assert first.turn_id != second.turn_id
    assert first.text == "first question"
    assert first.stop_event is stop
    assert first.call_index == 0
    assert first.hook_verdicts == {}
    assert first.hooks.taints == set()


def test_agent_starts_each_turn_with_fresh_state(tmp_path) -> None:
    class DirectModel:
        def propose(self, user_text):
            return FinalResponse(text=user_text)

    agent = OdessyAgent(
        model=DirectModel(), policy=OdessyPolicy(workspace_root=tmp_path), mcp_server=None,
    )

    async def run():
        stop = asyncio.Event()
        assert (await agent.run_turn("first", stop_event=stop)).final_text == "first"
        first = agent._turn
        assert first.stop_event is stop
        first.call_index = 3
        first.hooks.taints.add("first-turn-taint")
        first.hooks.counts["rule"] = 2
        first.hooks.stop = ("rule", "stop first turn")
        first.hook_verdicts[1] = (None, None, frozenset())
        stop.set()

        assert (await agent.run_turn("second")).final_text == "second"
        second = agent._turn
        assert second is not first
        assert second.turn_id != first.turn_id
        assert second.text == "second"
        assert second.call_index == 0
        assert second.stop_event is None
        assert not second.hooks.taints
        assert not second.hooks.counts
        assert second.hooks.stop is None
        assert not second.hook_verdicts

    asyncio.run(run())


def test_hook_state_is_a_real_turn_state() -> None:
    """Hooks receive the same TurnState type they always have."""

    assert isinstance(TurnContext().hooks, TurnState)
