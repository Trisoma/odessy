"""Regression tests for MemoryService confidence, expired-fact conflict, and cutoff format."""
from __future__ import annotations

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore, Invalid
from odessy.application.memory.service import MemoryService


def _make_memory_service(tmp_path, *, clock=None):
    store = ConversationStore(tmp_path / "conversations.sqlite3")
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project("Demo")
    service = MemoryService(store, clock=clock or (lambda: "2026-12-15T12:00:00.000000Z"))
    return store, project["id"], service


@pytest.mark.parametrize("confidence", [True, False])
def test_propose_rejects_bool_confidence(tmp_path, confidence: bool) -> None:
    _store, project_id, service = _make_memory_service(tmp_path)
    with pytest.raises(Invalid, match="confidence must be a number"):
        service.propose(project_id, "Always run pytest before pushing", confidence=confidence)


def test_propose_ignores_expired_facts_for_conflict_detection(tmp_path) -> None:
    _store, project_id, service = _make_memory_service(
        tmp_path,
        clock=lambda: "2026-12-15T12:00:00.000000Z",
    )
    service.create(
        project_id,
        "Run npm test before deploy",
        kind="task",
        expires_at="2026-12-10T00:00:00.000000Z",
    )

    candidate = service.propose(
        project_id,
        "Run npm test before deploy",
        kind="task",
        confidence=0.8,
    )
    assert candidate["conflict_with"] is None


def test_prune_stale_candidates_uses_utc_z_cutoff_matching_created_at(tmp_path) -> None:
    current = ["2026-12-15T12:00:00.000000Z"]
    _store, project_id, service = _make_memory_service(tmp_path, clock=lambda: current[0])

    # Created at the exact second of the cutoff, with sub-second offset 000000Z.
    current[0] = "2026-12-15T12:00:00.000000Z"
    service.propose(project_id, "Keep fresh candidate", confidence=0.8)

    # With max_age_days=0 at the exact same timestamp, created_at < cutoff must be False.
    removed = service.prune_stale_candidates(project_id, max_age_days=0, max_pending=200)
    assert removed == 0

    # Advancing by 1 microsecond makes the earlier candidate strictly older than cutoff.
    current[0] = "2026-12-15T12:00:00.000001Z"
    removed = service.prune_stale_candidates(project_id, max_age_days=0, max_pending=200)
    assert removed == 1
