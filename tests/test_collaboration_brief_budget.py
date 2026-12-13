"""Regression tests for brief budget accounting and reusable constraints iterables."""
from __future__ import annotations

from odessy.collaboration.brief import (
    BRIEF_HEADER,
    build_task_brief,
    memory_brief_provider,
)


def test_build_task_brief_accounts_for_section_headers_without_midline_truncation():
    fact_a = 'A' * 80
    fact_b = 'B' * 75
    max_chars = 256

    enriched = build_task_brief(
        'Run checks',
        facts=[{'text': fact_a}, {'text': fact_b}],
        max_chars=max_chars,
    )
    brief_part = enriched.split('\n\nTask:\n')[0]

    assert len(brief_part) <= max_chars
    assert f'- {fact_a}' in brief_part
    # fact_b does not fit once the "Approved project memory:\n" header is accounted for,
    # so it must be omitted cleanly rather than partially truncated mid-line.
    assert 'BBB' not in brief_part


def test_build_task_brief_accounts_for_constraints_header_and_separator():
    summary = 'Short summary.'
    constraint_a = 'C' * 60
    constraint_b = 'D' * 60
    header_and_summary = len(BRIEF_HEADER) + len(f'Conversation summary: {summary}')
    # Budget fits summary + Constraints header + constraint_a, but NOT constraint_b.
    max_chars = max(256, header_and_summary + 1 + len('Constraints:\n') + len(f'- {constraint_a}') + 10)

    enriched = build_task_brief(
        'Deploy',
        summary=summary,
        constraints=[constraint_a, constraint_b],
        max_chars=max_chars,
    )
    brief_part = enriched.split('\n\nTask:\n')[0]

    assert len(brief_part) <= max_chars
    assert f'- {constraint_a}' in brief_part
    assert 'DDD' not in brief_part


def test_memory_brief_provider_reuses_generator_constraints_across_calls():
    class _FakeMemory:
        def select_for_query(self, project_id, task, limit=5):
            return [{'text': 'Default branch is develop'}]

    provider = memory_brief_provider(
        _FakeMemory(),
        lambda: 'proj-1',
        constraints=(c for c in ('Never push force', 'Keep diffs minimal')),
    )

    first = provider('Task one')
    second = provider('Task two')

    for result in (first, second):
        assert '- Never push force' in result
        assert '- Keep diffs minimal' in result
