"""Extension schema v2: a fresh database and an upgrade from v1 end the same way."""
import sqlite3
import uuid

import pytest

from odessy.application.context.schema import (ADDED_COLUMNS, EXTENSION_VERSION, TABLES,
                                               migrate_extensions)
from odessy.application.conversations.store import ConversationStore
from odessy.application.retrieval.service import RetrievalService

#: The extension tables as version 1 created them, kept here so the upgrade path is
#: exercised against the shape an installed application actually has on disk.
V1 = '''
    CREATE TABLE retrieval_documents (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        path TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
        source_hash TEXT NOT NULL, status TEXT NOT NULL,
        chunks INTEGER NOT NULL DEFAULT 0, error TEXT,
        size INTEGER NOT NULL DEFAULT 0, verified_at TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        UNIQUE(project_id, path));
    CREATE TABLE retrieval_chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id TEXT NOT NULL REFERENCES retrieval_documents(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,
        chars INTEGER NOT NULL, source_hash TEXT NOT NULL, text TEXT NOT NULL);
    CREATE TABLE memory_facts (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        text TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
        revision INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'user',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
'''


def store_at(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    project = store.create_project('Work')
    return store, project['id']


def columns(connection, table):
    return {row[1] for row in connection.execute(f'PRAGMA table_info({table})')}


def version(connection, name):
    row = connection.execute('SELECT version FROM schema_extensions WHERE name = ?',
                             (name,)).fetchone()
    return None if row is None else row[0]


def test_fresh_database_gets_v2_with_the_new_column_and_tables(tmp_path):
    store, project_id = store_at(tmp_path)
    with store.connection() as db:
        migrate_extensions(db)
        assert {version(db, name) for name in TABLES} == {EXTENSION_VERSION}
        assert 'symbol_name' in columns(db, 'retrieval_chunks')
        for table in ('retrieval_chunk_vectors', 'memory_candidates'):
            assert db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                              (table,)).fetchone(), table
    store.close()


def test_upgrade_from_v1_adds_the_column_and_keeps_rows(tmp_path):
    store, project_id = store_at(tmp_path)
    document_id = uuid.uuid4().hex
    with store.connection() as db:
        db.executescript(V1)
        for name in TABLES:
            db.execute('INSERT INTO schema_extensions(name, version) VALUES (?, 1)', (name,))
        db.execute('INSERT INTO retrieval_documents (id, project_id, path, source_hash, '
                   'status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)',
                   (document_id, project_id, 'notes.md', 'hash', 'ready', 'now', 'now'))
        db.execute('INSERT INTO retrieval_chunks (document_id, seq, start_line, end_line, '
                   'chars, source_hash, text) VALUES (?,?,?,?,?,?,?)',
                   (document_id, 0, 1, 2, 17, 'hash', 'alpha beta\ngamma\n'))
        db.commit()
        db.execute('INSERT INTO memory_facts '
                   '(id, project_id, text, created_at, updated_at) VALUES (?,?,?,?,?)',
                   ('existing-fact', project_id, 'Keep this fact', 'now', 'now'))
        db.commit()
        preserved = {table: [dict(row) for row in db.execute(f'SELECT * FROM {table}')]
                     for table in ('projects', 'memory_facts', 'retrieval_documents',
                                   'retrieval_chunks')}
        core_version = db.execute('PRAGMA user_version').fetchone()[0]
        assert 'symbol_name' not in columns(db, 'retrieval_chunks')

        migrate_extensions(db)

        assert 'symbol_name' in columns(db, 'retrieval_chunks')
        assert {version(db, name) for name in TABLES} == {EXTENSION_VERSION}
        row = db.execute('SELECT * FROM retrieval_chunks').fetchone()
        assert row['text'] == 'alpha beta\ngamma\n' and row['symbol_name'] is None
    store.close()

    reopened = ConversationStore(tmp_path / 'conversations.sqlite3')
    with reopened.connection() as db:
        migrate_extensions(db)
        assert db.execute('PRAGMA user_version').fetchone()[0] == core_version
        assert {version(db, name) for name in TABLES} == {EXTENSION_VERSION}
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        for table, expected in preserved.items():
            actual = [dict(row) for row in db.execute(f'SELECT * FROM {table}')]
            if table == 'retrieval_chunks':
                for row in actual:
                    assert row.pop('symbol_name') is None
            elif table == 'memory_facts':
                for row in actual:
                    assert row.pop('kind') == 'fact'
                    assert row.pop('conversation_id') is None
                    assert row.pop('scope') == 'project'
                    assert row.pop('expires_at') is None
                    assert row.pop('last_used_at') is None
            assert actual == expected
    service = RetrievalService(reopened, project_workspace=None, read_file=None,
                               session_conversation=None)
    service._fts = False
    citation = service.retrieve(project_id, 'alpha')['citations'][0]
    assert citation['text'] == 'alpha beta\ngamma\n'
    assert (citation['start_line'], citation['end_line']) == (1, 2)
    reopened.close()


def test_running_the_migration_twice_changes_nothing(tmp_path):
    store, _ = store_at(tmp_path)
    with store.connection() as db:
        migrate_extensions(db)
        first = {table: columns(db, table) for table in ('retrieval_chunks', 'memory_candidates')}
        migrate_extensions(db)
        second = {table: columns(db, table) for table in first}
        assert second == first
        assert {version(db, name) for name in TABLES} == {EXTENSION_VERSION}
    store.close()


def test_a_future_version_is_refused_not_downgraded(tmp_path):
    store, _ = store_at(tmp_path)
    with store.connection() as db:
        migrate_extensions(db)
        db.execute("UPDATE schema_extensions SET version = ? WHERE name = 'retrieval'",
                   (EXTENSION_VERSION + 1,))
        db.commit()
        with pytest.raises(sqlite3.OperationalError, match='newer than supported'):
            migrate_extensions(db)
        # The refused migration left the recorded version alone.
        assert version(db, 'retrieval') == EXTENSION_VERSION + 1
    store.close()


def test_every_added_column_is_also_in_the_create_statement(tmp_path):
    """A fresh database must not depend on the ALTER path."""

    store, _ = store_at(tmp_path)
    with store.connection() as db:
        migrate_extensions(db)
        for table, column, _statement in ADDED_COLUMNS:
            assert column in columns(db, table), (table, column)
    store.close()
