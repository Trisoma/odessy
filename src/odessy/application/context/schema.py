"""Versioned extension schema for context, memory and retrieval.

All tables are prefixed ``context_``/``memory_``/``retrieval_`` and versioned in the
core ``schema_extensions`` table. The core ``PRAGMA user_version`` stays owned by
the conversation store and is never touched here.

A fresh database gets the current shape from ``CREATE TABLE IF NOT EXISTS``. An
existing one keeps its tables, so a column added to a table that already exists is
applied by a guarded ``ALTER TABLE`` — SQLite has no ``ADD COLUMN IF NOT EXISTS``.
Both paths end at the same version, which is what an installed application upgrades
through. Migrations are idempotent and run after core setup.
"""
from __future__ import annotations

import sqlite3

EXTENSION_VERSION = 4
TABLES = ('context', 'memory', 'retrieval')

#: Columns added to a table that may already exist, as literal statements. Each one
#: is applied only when ``PRAGMA table_info`` does not report the column, so the
#: same migration serves a fresh database and an upgrade.
ADDED_COLUMNS = (
    ('retrieval_chunks', 'symbol_name',
     'ALTER TABLE retrieval_chunks ADD COLUMN symbol_name TEXT'),
    ('memory_facts', 'kind',
     "ALTER TABLE memory_facts ADD COLUMN kind TEXT NOT NULL DEFAULT 'fact'"),
    ('memory_facts', 'conversation_id',
     'ALTER TABLE memory_facts ADD COLUMN conversation_id TEXT'),
    ('memory_facts', 'scope',
     "ALTER TABLE memory_facts ADD COLUMN scope TEXT NOT NULL DEFAULT 'project'"),
    ('memory_facts', 'expires_at',
     'ALTER TABLE memory_facts ADD COLUMN expires_at TEXT'),
    ('memory_facts', 'last_used_at',
     'ALTER TABLE memory_facts ADD COLUMN last_used_at TEXT'),
    ('memory_candidates', 'scope',
     "ALTER TABLE memory_candidates ADD COLUMN scope TEXT NOT NULL DEFAULT 'project'"),
    ('memory_candidates', 'expires_at',
     'ALTER TABLE memory_candidates ADD COLUMN expires_at TEXT'),
)

SCHEMA = """
    CREATE TABLE IF NOT EXISTS context_summaries (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,
        through_sequence INTEGER NOT NULL,
        source_hash TEXT NOT NULL,
        text TEXT NOT NULL,
        method TEXT NOT NULL,
        created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS context_summaries_latest
        ON context_summaries(conversation_id, through_sequence DESC);
    CREATE TABLE IF NOT EXISTS context_usage (
        conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,
        summary_json TEXT,
        memory_ids_json TEXT NOT NULL,
        citations_json TEXT NOT NULL,
        chars_used INTEGER NOT NULL,
        budget_chars INTEGER NOT NULL,
        method TEXT NOT NULL,
        updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS memory_facts (
        id TEXT PRIMARY KEY,
        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
        scope TEXT NOT NULL DEFAULT 'project',
        text TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        revision INTEGER NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'user',
        kind TEXT NOT NULL DEFAULT 'fact',
        conversation_id TEXT,
        expires_at TEXT,
        last_used_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS memory_facts_project
        ON memory_facts(project_id, enabled, updated_at, id);
    -- v2/v4: a user's own words are no longer the only source, and `status` is the whole
    -- boundary — an extracted candidate is inert until someone approves it.
    CREATE TABLE IF NOT EXISTS memory_candidates (
        id TEXT PRIMARY KEY,
        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
        scope TEXT NOT NULL DEFAULT 'project',
        conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
        kind TEXT NOT NULL DEFAULT 'fact',
        text TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0.7,
        status TEXT NOT NULL DEFAULT 'pending',
        conflict_with TEXT,
        expires_at TEXT,
        created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS memory_candidates_pending
        ON memory_candidates(project_id, status, created_at);
    CREATE TABLE IF NOT EXISTS retrieval_documents (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        path TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0,
        source_hash TEXT NOT NULL,
        status TEXT NOT NULL,
        chunks INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        size INTEGER NOT NULL DEFAULT 0,
        verified_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(project_id, path));
    CREATE TABLE IF NOT EXISTS retrieval_chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id TEXT NOT NULL REFERENCES retrieval_documents(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL,
        start_line INTEGER NOT NULL,
        end_line INTEGER NOT NULL,
        chars INTEGER NOT NULL,
        source_hash TEXT NOT NULL,
        text TEXT NOT NULL,
        symbol_name TEXT);
    CREATE INDEX IF NOT EXISTS retrieval_chunks_document
        ON retrieval_chunks(document_id, seq);
    -- v2: one row per embedded chunk. No row means "not embedded", which is how a
    -- project without an embedding backend keeps exactly its previous behaviour.
    CREATE TABLE IF NOT EXISTS retrieval_chunk_vectors (
        chunk_id INTEGER PRIMARY KEY REFERENCES retrieval_chunks(id) ON DELETE CASCADE,
        model_id TEXT NOT NULL,
        dims INTEGER NOT NULL,
        vector BLOB NOT NULL,
        created_at TEXT NOT NULL);
    -- v4: optional embeddings for hybrid lexical + vector memory recall.
    CREATE TABLE IF NOT EXISTS memory_fact_vectors (
        fact_id TEXT PRIMARY KEY REFERENCES memory_facts(id) ON DELETE CASCADE,
        model_id TEXT NOT NULL,
        dims INTEGER NOT NULL,
        vector BLOB NOT NULL,
        created_at TEXT NOT NULL);
"""


def _columns(connection: sqlite3.Connection, table: str) -> set:
    return {row[1] for row in connection.execute(f'PRAGMA table_info({table})')}


def _column_notnull(connection: sqlite3.Connection, table: str, column: str) -> bool:
    for row in connection.execute(f'PRAGMA table_info({table})'):
        if row[1] == column:
            return bool(row[3])
    return False


def _relax_project_id_notnull(connection: sqlite3.Connection) -> None:
    """Allow NULL project_id for global-scoped memory rows on upgraded DBs."""
    if _column_notnull(connection, 'memory_facts', 'project_id'):
        connection.executescript("""
            CREATE TABLE memory_facts_v4 (
                id TEXT PRIMARY KEY,
                project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                scope TEXT NOT NULL DEFAULT 'project',
                text TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                revision INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'user',
                kind TEXT NOT NULL DEFAULT 'fact',
                conversation_id TEXT,
                expires_at TEXT,
                last_used_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL);
            INSERT INTO memory_facts_v4 (
                id, project_id, scope, text, enabled, revision, source, kind,
                conversation_id, expires_at, last_used_at, created_at, updated_at)
            SELECT
                id, project_id, scope, text, enabled, revision, source, kind,
                conversation_id, expires_at, last_used_at, created_at, updated_at
            FROM memory_facts;
            DROP TABLE memory_facts;
            ALTER TABLE memory_facts_v4 RENAME TO memory_facts;
            CREATE INDEX IF NOT EXISTS memory_facts_project
                ON memory_facts(project_id, enabled, updated_at, id);
            CREATE INDEX IF NOT EXISTS memory_facts_scope
                ON memory_facts(scope, enabled, updated_at, id);
        """)
    if _column_notnull(connection, 'memory_candidates', 'project_id'):
        connection.executescript("""
            CREATE TABLE memory_candidates_v4 (
                id TEXT PRIMARY KEY,
                project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                scope TEXT NOT NULL DEFAULT 'project',
                conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
                kind TEXT NOT NULL DEFAULT 'fact',
                text TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.7,
                status TEXT NOT NULL DEFAULT 'pending',
                conflict_with TEXT,
                expires_at TEXT,
                created_at TEXT NOT NULL);
            INSERT INTO memory_candidates_v4 (
                id, project_id, scope, conversation_id, kind, text, confidence,
                status, conflict_with, expires_at, created_at)
            SELECT
                id, project_id, scope, conversation_id, kind, text, confidence,
                status, conflict_with, expires_at, created_at
            FROM memory_candidates;
            DROP TABLE memory_candidates;
            ALTER TABLE memory_candidates_v4 RENAME TO memory_candidates;
            CREATE INDEX IF NOT EXISTS memory_candidates_pending
                ON memory_candidates(project_id, status, created_at);
            CREATE INDEX IF NOT EXISTS memory_candidates_scope
                ON memory_candidates(scope, status, created_at);
        """)


def migrate_extensions(connection: sqlite3.Connection) -> None:
    """Create/upgrade extension tables exactly once per version.

    Application composition calls this with the store's serialized connection.
    Re-running it against the same database is a no-op; a future version is not
    silently downgraded (the version row is only advanced here).
    """
    for name in TABLES:
        row = connection.execute(
            'SELECT version FROM schema_extensions WHERE name = ?', (name,)).fetchone()
        if row is not None and row[0] > EXTENSION_VERSION:
            raise sqlite3.OperationalError(
                f'{name} extension schema {row[0]} is newer than supported {EXTENSION_VERSION}')
    connection.executescript(SCHEMA)
    for table, column, statement in ADDED_COLUMNS:
        if column not in _columns(connection, table):
            connection.execute(statement)
    _relax_project_id_notnull(connection)
    connection.execute(
        'CREATE INDEX IF NOT EXISTS memory_facts_scope '
        'ON memory_facts(scope, enabled, updated_at, id)')
    connection.execute(
        'CREATE INDEX IF NOT EXISTS memory_candidates_scope '
        'ON memory_candidates(scope, status, created_at)')
    for name in TABLES:
        connection.execute(
            'INSERT INTO schema_extensions(name, version) VALUES (?, ?) '
            'ON CONFLICT(name) DO UPDATE SET version = excluded.version '
            'WHERE excluded.version > schema_extensions.version',
            (name, EXTENSION_VERSION))
    connection.commit()
