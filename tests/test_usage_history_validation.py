"""Regression tests for UsageHistory query validation and connection cleanup."""
from __future__ import annotations

import sqlite3

import pytest

from odessy.models import usage_history
from odessy.models.usage_history import UsageHistory


@pytest.mark.parametrize('days', [False, True, 7.0, '7'])
def test_usage_history_query_rejects_bool_and_non_int_days(tmp_path, days):
    history = UsageHistory(tmp_path / 'usage.sqlite3')
    with pytest.raises(ValueError, match='Unsupported range'):
        history.query(days=days)


@pytest.mark.parametrize(
    ('limit', 'offset'),
    [
        (True, 0),
        (False, 0),
        (1.5, 0),
        (10, False),
        (10, True),
        (10, 1.5),
    ],
)
def test_usage_history_query_rejects_bool_and_non_int_pagination(tmp_path, limit, offset):
    history = UsageHistory(tmp_path / 'usage.sqlite3')
    with pytest.raises(ValueError, match='Invalid pagination'):
        history.query(days=0, limit=limit, offset=offset)


def test_usage_history_connect_closes_db_when_schema_init_fails(tmp_path, monkeypatch):
    closed = []

    class _FailingConn:
        row_factory = None

        def execute(self, sql, *args):
            raise sqlite3.OperationalError('disk I/O error')

        def close(self):
            closed.append(True)

    monkeypatch.setattr(usage_history.sqlite3, 'connect', lambda *a, **kw: _FailingConn())
    history = UsageHistory(tmp_path / 'usage.sqlite3')

    with pytest.raises(sqlite3.OperationalError, match='disk I/O error'):
        history._connect()

    assert closed == [True]
