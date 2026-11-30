"""Hook/gate helpers read the context they are given, not just self._turn.

PR-2 makes the turn context an explicit argument. A helper must use the ctx it
receives even when another turn has replaced the agent's self._turn attribute.
"""

from __future__ import annotations

import asyncio

from odessy.runtime.agent_loop import OdessyAgent
from odessy.runtime.turn_state import TurnContext


def test_hook_context_uses_the_supplied_context(monkeypatch) -> None:
    """_hook_context reads turn_id/call_index/text from ctx, not self._turn."""

    agent = object.__new__(OdessyAgent)
    supplied = TurnContext(turn_id="explicit-id", text="explicit text", call_index=7)
    # The agent's own turn holds different values; supplying ctx must win.
    agent._turn = TurnContext(turn_id="agent-id", text="agent text", call_index=1)

    # _hook_context needs a policy; use a minimal stub with the methods it calls.
    class StubPolicy:
        def requirement_for(self, request, decision):
            return None

        def execution_plan(self, request, decision):
            return {}

        def isolation_for(self, name):
            return "preferred"

    agent._policy = StubPolicy()

    request = type("Request", (), {"name": "terminal.run", "arguments": {}})()
    decision = type("Decision", (), {})()

    context = agent._hook_context(request, decision, ctx=supplied)

    assert context["session"]["turn_id"] == "explicit-id"
    assert context["session"]["call_index"] == 7


def test_hook_stop_text_uses_the_supplied_context(monkeypatch) -> None:
    agent = object.__new__(OdessyAgent)
    agent._turn = TurnContext()

    stopped = TurnContext()
    stopped.hooks.stop = ("rules", "a rule stopped the turn")

    assert agent._hook_stop_text(ctx=stopped) == "Stopped by the rules hook: a rule stopped the turn"
    assert agent._hook_stop_text() is None
