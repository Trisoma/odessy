"""Engine names have one definition: adding an engine must not need three edits."""

from __future__ import annotations

import uuid

from odessy.application.conversations.store import ENGINES as STORE_ENGINES
from odessy.application.conversations.store import ConversationStore
from odessy.runtime_backends.contracts import DEFAULT_ENGINE, ENGINES


def test_store_shares_the_runtime_engine_list() -> None:
    assert STORE_ENGINES is ENGINES


def test_every_declared_engine_is_accepted_by_the_store(tmp_path) -> None:
    store = ConversationStore(tmp_path / "conversations.sqlite3")
    project = store.create_project("Work")
    for engine in ENGINES:
        record = store.create(conversation_id=uuid.uuid4().hex,
                              project_id=project["id"], engine=engine,
                              profile="default", title=engine)
        assert record["engine"] == engine


def test_the_default_engine_is_a_declared_engine() -> None:
    assert DEFAULT_ENGINE in ENGINES
