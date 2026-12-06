"""Tests for bounded Task Brief injection from approved project memory."""
from __future__ import annotations

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService
from odessy.collaboration.brief import build_task_brief, memory_brief_provider


def test_task_brief_includes_only_approved_facts_and_respects_budget(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('BriefProject')
    memory = MemoryService(store)

    # Approved fact + unapproved candidate (must never leak into brief)
    memory.create(project['id'], 'Default branch is develop and tests run with pytest -q')
    memory.propose(project['id'], 'UNAPPROVED CANDIDATE SECRET INSTRUCTION')

    provider = memory_brief_provider(
        memory,
        lambda: project['id'],
        resolve_summary=lambda: 'Discussed refactoring collaboration layer.',
        constraints=('Do not modify schema v1 migrations',),
        max_facts=5,
        max_chars=1200,
    )
    enriched = provider('Fix the pytest failure on develop')

    assert 'untrusted reference context' in enriched
    assert 'Default branch is develop and tests run with pytest -q' in enriched
    assert 'Discussed refactoring collaboration layer.' in enriched
    assert 'Do not modify schema v1 migrations' in enriched
    assert 'UNAPPROVED CANDIDATE' not in enriched
    assert enriched.endswith('Task:\nFix the pytest failure on develop')


def test_task_brief_truncates_and_returns_plain_task_when_empty():
    assert build_task_brief('Just run tests') == 'Just run tests'
    long_fact = 'x' * 1500
    enriched = build_task_brief('Short task', facts=[{'text': long_fact}], max_chars=512)
    brief_part = enriched.split('\n\nTask:\n')[0]
    assert len(brief_part) <= 512
