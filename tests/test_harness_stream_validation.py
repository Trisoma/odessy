from __future__ import annotations

from odessy.runtime_backends.harness.stream import TurnStream


def test_turn_stream_ignores_bool_previous_turn() -> None:
    stream = TurnStream("sess-1", previous_turn=True)
    events = stream.feed(
        {
            "type": "frame",
            "sessionId": "sess-1",
            "turn": 1,
            "chunk": {"type": "text-delta", "text": "hello"},
        }
    )
    assert len(events) == 1
    assert events[0].text == "hello"
    assert stream.snapshot()["late"] == 0


def test_feed_notification_guards_non_mapping_payloads() -> None:
    stream = TurnStream("sess-1")
    assert stream.feed_notification("not-a-dict") == []  # type: ignore[arg-type]
    assert stream.feed_notification({"method": "session/update", "params": ["bad"]}) == []
    assert stream.feed_notification({"method": "session/update", "params": {"update": "bad"}}) == []
    assert stream.snapshot()["malformed"] == 3

    events = stream.feed_notification(
        {
            "method": "session/update",
            "params": {
                "turn": 1,
                "update": {
                    "sessionUpdate": "tool_call",
                    "title": "filesystem.read",
                    "status": "in_progress",
                    "toolCallId": "call-1",
                    "toolCall": "not-a-mapping",
                },
            },
        }
    )
    assert len(events) == 1
    assert events[0].name == "filesystem.read"
    assert events[0].call_id == "call-1"
