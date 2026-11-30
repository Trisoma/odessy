"""TurnContext owns turn-scoped state without changing what the agent reads."""

from __future__ import annotations

import asyncio

from odessy.runtime.hook_rules import TurnState
from odessy.runtime.turn_state import TurnContext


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


def test_one_turn_cannot_inherit_state_from_another() -> None:
    turn = TurnContext.start("first")
    turn.call_index = 3
    turn.hooks.taints.add("saw-secret")
    turn.hook_verdicts[1] = ("kept",)

    # A new turn replaces the whole context; none of that state survives.
    next_turn = TurnContext.start("second")
    assert next_turn.call_index == 0
    assert next_turn.hooks.taints == set()
    assert next_turn.hook_verdicts == {}


def test_hook_state_is_a_real_turn_state() -> None:
    """Hooks receive the same TurnState type they always have."""

    assert isinstance(TurnContext().hooks, TurnState)
