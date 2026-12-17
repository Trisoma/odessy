from __future__ import annotations

from typing import Any

from odessy.runtime_backends.harness.questions import HarnessQuestionBridge


def _frame(request_id: str, *, session_id: str = "sess-1", turn: int = 1) -> dict[str, Any]:
    return {
        "type": "question",
        "sessionId": session_id,
        "turn": turn,
        "requestId": request_id,
        "questions": [{"id": "q1", "question": "Proceed?"}],
    }


def test_observe_drops_pending_record_when_loop_unavailable() -> None:
    sent: list[dict[str, Any]] = []

    async def asker(question):
        return {"status": "ok", "answer": "yes"}

    bridge = HarnessQuestionBridge(
        send=lambda payload: (sent.append(dict(payload)), True)[1],
        asker=asker,
        loop=lambda: None,
    )
    bridge.begin_turn(1, session_id="sess-1")
    bridge.observe(_frame("req-1"))

    assert bridge.pending == []
    assert len(sent) == 1
    assert sent[0] == {"type": "cancel", "requestId": "req-1", "reason": "rejected"}

    # Closing or ending the turn must not emit a duplicate cancel for req-1.
    bridge.end_turn()
    assert len(sent) == 1


def test_observe_drops_pending_record_when_call_soon_threadsafe_raises() -> None:
    sent: list[dict[str, Any]] = []

    class _ClosingLoop:
        def is_closed(self) -> bool:
            return False

        def call_soon_threadsafe(self, *args, **kwargs) -> None:
            raise RuntimeError("Event loop is closed")

    async def asker(question):
        return {"status": "ok", "answer": "yes"}

    bridge = HarnessQuestionBridge(
        send=lambda payload: (sent.append(dict(payload)), True)[1],
        asker=asker,
        loop=lambda: _ClosingLoop(),  # type: ignore[return-value]
    )
    bridge.begin_turn(1, session_id="sess-1")
    bridge.observe(_frame("req-2"))

    assert bridge.pending == []
    assert sent == [{"type": "cancel", "requestId": "req-2", "reason": "rejected"}]


def test_end_turn_prevents_subsequent_questions_from_binding() -> None:
    sent: list[dict[str, Any]] = []

    async def asker(question):
        return {"status": "ok", "answer": "yes"}

    bridge = HarnessQuestionBridge(
        send=lambda payload: (sent.append(dict(payload)), True)[1],
        asker=asker,
        loop=lambda: None,
    )
    bridge.begin_turn(1, session_id="sess-1")
    bridge.end_turn()

    assert bridge.snapshot()["turn"] is None
    bridge.observe(_frame("req-after-end"))
    assert bridge.pending == []
    assert bridge.stats.accepted == 0
    assert bridge.stats.rejected == 1
    assert sent == [{"type": "cancel", "requestId": "req-after-end", "reason": "rejected"}]
