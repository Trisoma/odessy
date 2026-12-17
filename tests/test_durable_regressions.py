"""Regression tests for SessionStore bounds, malformed records, and atomic temp writes."""
from __future__ import annotations

import json
import threading

import pytest

from odessy.application.durable import ADMITTED, QUEUED, SessionStore, restore_state

SESSION_A = "0123456789abcdef0123456789abcdef"
SESSION_B = "fedcba9876543210fedcba9876543210"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"projection_limit": True},
        {"projection_limit": False},
        {"projection_limit": 1.5},
        {"projection_bytes": True},
        {"turn_limit": True},
        {"turn_limit": "10"},
    ],
)
def test_session_store_rejects_bool_and_non_int_bounds(tmp_path, kwargs):
    with pytest.raises(ValueError, match="positive integers"):
        SessionStore(tmp_path / "sessions", **kwargs)


def test_load_rejects_boolean_cursor_bounds(tmp_path):
    store = SessionStore(tmp_path / "sessions")
    record = store.new_record(SESSION_A, engine="harness", workspace="/w")
    store.save(record)

    record["cursor"] = {"first": True, "last": 1, "dropped": 0}
    store.path(SESSION_A).write_text(json.dumps(record), encoding="utf-8")
    assert store.load(SESSION_A).verdict == "unreadable"

    record["cursor"] = {"first": 0, "last": False, "dropped": 0}
    store.path(SESSION_A).write_text(json.dumps(record), encoding="utf-8")
    assert store.load(SESSION_A).verdict == "unreadable"


def test_restore_state_tolerates_non_mapping_turns_and_bad_dropped_cursor():
    record = {
        "turns": [
            "corrupted-entry",
            123,
            None,
            {"id": "t1", "status": QUEUED, "text": "hello"},
            {"id": "t2", "status": ADMITTED, "text": "world"},
        ],
        "cursor": {"first": 1, "last": 5, "dropped": "not-an-int"},
    }
    state = restore_state(record)
    assert [item["id"] for item in state["incomplete"]] == ["t1", "t2"]
    assert state["first_cursor"] == 1
    assert state["last_cursor"] == 5
    assert state["dropped"] == 0


def test_list_records_does_not_crash_on_non_numeric_updated_or_corrupt_turns(tmp_path):
    store = SessionStore(tmp_path / "sessions")
    rec_a = store.new_record(SESSION_A, engine="harness", workspace="/w")
    rec_b = store.new_record(SESSION_B, engine="harness", workspace="/w")
    store.save(rec_a)
    store.save(rec_b)

    rec_a["updated"] = "not-a-timestamp"
    rec_a["turns"] = ["bad-turn", {"id": "t1", "status": QUEUED, "text": "hi"}]
    rec_a["cursor"] = {"first": 0, "last": 0, "dropped": "bad"}
    store.path(SESSION_A).write_text(json.dumps(rec_a), encoding="utf-8")

    summaries = store.list_records()
    assert len(summaries) == 2
    assert summaries[0]["session"] == SESSION_B
    assert summaries[1]["session"] == SESSION_A
    assert summaries[1]["incomplete"] == ["t1"]


def test_concurrent_saves_use_unique_temp_files_without_racing(tmp_path):
    store = SessionStore(tmp_path / "sessions")
    errors: list[Exception] = []
    barrier = threading.Barrier(4)

    def worker(idx: int) -> None:
        try:
            barrier.wait()
            for step in range(10):
                rec = store.new_record(SESSION_A, engine="harness", workspace=f"/w/{idx}/{step}")
                store.save(rec)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert store.load(SESSION_A).usable
    assert list(store.root.glob("*.tmp")) == []
