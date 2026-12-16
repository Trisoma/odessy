from __future__ import annotations

import pytest

from odessy.application import execution_access


@pytest.fixture(autouse=True)
def _clean():
    execution_access.reset()
    yield
    execution_access.reset()


def test_configure_clears_previous_session_grants() -> None:
    execution_access.configure("token-v1", "/ws/one")
    first = execution_access.issue("pairing-1", "/ws/one", now=100.0)
    assert execution_access.grant_for(first) is not None

    execution_access.configure("token-v2", "/ws/two")

    assert execution_access.validate(first, now=101.0) is False
    assert execution_access.grant_for(first) is None


def test_repeated_configure_does_not_exhaust_max_grants() -> None:
    for idx in range(execution_access.MAX_GRANTS + 5):
        token = f"token-{idx}"
        execution_access.configure(token, "/ws")
        issued = execution_access.issue(f"pairing-{idx}", "/ws", now=100.0)
        assert issued == token


def test_grant_for_returns_none_for_non_string_and_unhashable_values() -> None:
    execution_access.configure("token-1", "/ws")
    execution_access.issue("pairing-1", "/ws", now=100.0)

    assert execution_access.grant_for(None) is None
    assert execution_access.grant_for({"token": "token-1"}) is None
    assert execution_access.grant_for(["token-1"]) is None
