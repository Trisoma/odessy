"""Hook/gate helpers read the context they are given, not just self._turn.

PR-2 makes the turn context an explicit argument. A helper must use the ctx it
receives even when another turn has replaced the agent's self._turn attribute.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from odessy.runtime.agent_loop import OdessyAgent
from odessy.runtime.hooks import HookVerdict
from odessy.runtime.turn_state import TurnContext
from odessy.runtime.types import PolicyDecision, ToolCall, ToolRequest


def test_hook_context_uses_the_supplied_context() -> None:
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
    assert context["request"] == "explicit text"


def test_hook_stop_text_uses_the_supplied_context() -> None:
    agent = object.__new__(OdessyAgent)
    agent._turn = TurnContext()

    stopped = TurnContext()
    stopped.hooks.stop = ("rules", "a rule stopped the turn")

    assert agent._hook_stop_text(ctx=stopped) == "Stopped by the rules hook: a rule stopped the turn"
    assert agent._hook_stop_text() is None


def _agent_with_screened_tools() -> OdessyAgent:
    agent = object.__new__(OdessyAgent)
    agent._turn = TurnContext(turn_id="other", text="other request")
    agent._config_guard = None
    agent._policy = SimpleNamespace(
        evaluate=lambda request: PolicyDecision("allow", "policy allows"),
        requirement_for=lambda request, decision: None,
        execution_plan=lambda request, decision: {},
        isolation_for=lambda name: "preferred",
    )
    agent._hooks = SimpleNamespace(tampered=None, screens=lambda request, risk: True)
    return agent


def test_evaluate_uses_supplied_verdict_and_denies_when_missing() -> None:
    agent = _agent_with_screened_tools()
    supplied = TurnContext()
    request = ToolRequest("test.read")
    agent._turn.hook_verdicts[id(request)] = (request, HookVerdict(), frozenset())

    assert agent._evaluate(request).allowed
    assert agent._evaluate(request, ctx=supplied).rule == "hook:unscreened"

    verdict = HookVerdict(action="deny", reason="blocked here", hook="test")
    supplied.hook_verdicts[id(request)] = (request, verdict, frozenset())
    decision = agent._evaluate(request, ctx=supplied)
    assert decision.action == "deny"
    assert "blocked here" in decision.reason


def test_post_tool_hooks_update_only_the_supplied_turn() -> None:
    agent = _agent_with_screened_tools()
    supplied = TurnContext(turn_id="supplied")
    agent._turn.hooks.taints.add("existing")
    agent._hooks.verify = lambda: agent._hooks

    async def post_tool(request, result, risk, context, state):
        assert context["session"]["turn_id"] == "supplied"
        assert state is supplied.hooks
        return [{"hook": "test", "taint": ["review"], "stop": True, "reason": "finished"}]

    agent._hooks.post_tool = post_tool
    asyncio.run(agent._post_tool_hooks(ToolRequest("test.read"), {}, [], ctx=supplied))

    assert supplied.hooks.taints == {"review"}
    assert supplied.hooks.stop == ("test", "finished")
    assert agent._turn.hooks.taints == {"existing"}
    assert agent._turn.hooks.stop is None


def test_batch_confirmation_uses_the_supplied_turn(monkeypatch) -> None:
    agent = _agent_with_screened_tools()
    supplied = TurnContext()
    calls = [ToolCall(str(i), ToolRequest("test.read", {"item": i})) for i in range(3)]
    for call, action in zip(calls, ("confirm", "confirm", "deny")):
        request = call.request
        verdict = HookVerdict(action=action, reason="turn rule", hook="test")
        supplied.hook_verdicts[id(request)] = (request, verdict, frozenset())
        agent._turn.hook_verdicts[id(request)] = (request, HookVerdict(), frozenset())

    def confirm_batch(items):
        assert [request for _, request in items] == [call.request for call in calls[:2]]
        return [True, False]

    agent._confirm_action = None
    agent._confirm_batch = confirm_batch
    agent._target_identity = lambda request, registry: {}
    monkeypatch.setattr(
        "odessy.authority.action_approval.build_action_approval",
        lambda request, decision, policy, *, call_id, execution_target: call_id,
    )

    answers = asyncio.run(agent._ask_batch(calls, {}, [], ctx=supplied))

    assert answers == {id(calls[0]): (True, "0"), id(calls[1]): (False, "1")}
