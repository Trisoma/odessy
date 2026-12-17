# SQL and SQLite in Odessy

## Storage ownership and source baseline

Conversation history and usage accounting live in separate local SQLite files;
no database server is required. Before diagnosing missing chat history, verify
which service and profile are active rather than assuming the working directory
or install folder owns the data.

| Store | Source | Contents |
| --- | --- | --- |
| `conversations.sqlite3` | [Conversation store](../../src/odessy/application/conversations/store.py) and [context extensions](../../src/odessy/application/context/schema.py) | Saved history, context, memory and indexed excerpts |
| `usage-history.sqlite3` | [Usage history](../../src/odessy/models/usage_history.py) | Provider-reported usage and cost, not prompt text |
| Session JSON and backups | [Durable session state](../../src/odessy/application/durable.py) | Session lifecycle, separate from the conversation database |

The conversation store was added in PR #67 (`b89361b`); `80f2580` is the earlier
storage baseline. See [history and continuation](../ui/conversation-history.md)
for the distinction between Custom and Harness.

## Conversation schema

Find the schema and migrations in the source links above. Core migrations use
`PRAGMA user_version`; context, memory and retrieval own their version records
in `schema_extensions`. A saved workspace binding records identity, not a grant.
The [live session adapter](../../src/odessy/application/basics_integration.py)
checks the current workspace and engine before permitting continuation.

## Transactions, revisions and failures

Use the service methods for writes. Direct SQL edits bypass authority and revision
checks. On a revision conflict, reload and review before retrying. Bind query
values as parameters, keep each connection inside its owning operation, and keep
blocking work off the event loop. The store tests cover rollback, stale revisions,
event deduplication, and refusal to reset a newer or corrupt core database.

## Safe inspection and backup

Prefer the supported history/export and usage interfaces. For diagnosis, use the
following Python recipe with the path to an existing database you own. It prints
schema metadata without reading chat contents or creating a new database.

```python
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

path = Path(sys.argv[1]).resolve(strict=True)
with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
    db.execute('PRAGMA query_only = ON')
    print(db.execute('PRAGMA user_version').fetchone())
    print(db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall())
```

Save the recipe as `inspect_history.py` and run it with the absolute database path
as its only argument. Read-only mode neither grants access to another user's
profile nor makes it safe to share private data. Treat memory, excerpts, and
transcripts as sensitive; redaction is not encryption.

Use SQLite's backup API for a consistent backup while the service is running, or
stop the owning service cleanly before copying the profile. Copying only the main
file can omit updates in its WAL. Do not delete `-wal` or `-shm` files to unlock a
running service, overwrite a live database, or run manual migrations on user data.

## Contributor verification

From the checkout root, run the storage and context fixtures:

```powershell
python -m pytest -q tests/test_conversation_store.py tests/test_usage_history.py tests/test_memory_service.py tests/test_retrieval_service.py tests/test_context_service.py
```

A source fixture does not verify an installed build or migration from an arbitrary
released profile.
