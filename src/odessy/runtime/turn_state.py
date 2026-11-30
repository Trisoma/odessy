"""The mutable state that belongs to one turn, owned by one value object.

An agent instance lives for a whole session, but five of its fields belong to a
single turn: the hook verdicts, the hook state (taints/counts/stop), the turn id,
the user's text and the call index. Keeping them as loose attributes meant every
turn reset five of them by hand; forgetting one leaked state across turns.

``TurnContext`` groups those fields so a turn owns one object instead. This step
only changes ownership — the agent reads the same values through aliases — so
behavior is unchanged. Later steps can pass the context explicitly to the gate,
hooks and dispatcher instead of reading it off ``self``.

``TurnState`` stays in :mod:`odessy.runtime.hook_rules`: hooks and their tests
import it from there, and moving it would change that public import path.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import uuid
from typing import TYPE_CHECKING, Any

from odessy.runtime.hook_rules import TurnState

if TYPE_CHECKING:  # pragma: no cover - typing only
    from odessy.runtime.hooks import HookVerdict
    from odessy.runtime.types import ToolRequest


@dataclass
class TurnContext:
    """Everything mutable that is scoped to one turn.

    ``hook_verdicts`` is keyed by ``id(request)``; the request is kept beside its
    verdict so a recycled id cannot match a stale verdict.
    """

    turn_id: str = ""
    text: str = ""
    call_index: int = 0
    stop_event: asyncio.Event | None = None
    hooks: TurnState = field(default_factory=TurnState)
    hook_verdicts: dict[int, tuple[Any, Any, frozenset[str]]] = field(default_factory=dict)

    @classmethod
    def start(cls, text: str, stop_event: asyncio.Event | None = None) -> TurnContext:
        """Begin a turn with a fresh identity and no inherited state."""

        return cls(turn_id=uuid.uuid4().hex[:12], text=text, stop_event=stop_event)
