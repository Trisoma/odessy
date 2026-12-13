"""Regression tests for HarnessMemoryInjector fingerprint reset and rollback."""
from __future__ import annotations

import asyncio

import pytest

from odessy.application.context.harness_memory import (
    HarnessMemoryInjector,
    wrap_harness_runtime,
)


class _StubContextService:
    def __init__(self, prefix: str = '', fingerprint: str = '') -> None:
        self.prefix = prefix
        self.fingerprint = fingerprint

    def prepare_memory_prefix(self, conversation_id: str, *, query: str, max_chars: int) -> dict[str, str]:
        return {'prefix': self.prefix, 'fingerprint': self.fingerprint}


def test_format_turn_text_clears_fingerprint_when_memory_becomes_empty():
    ctx = _StubContextService(prefix='Memory: fact A', fingerprint='fp-1')
    injector = HarnessMemoryInjector(ctx)

    first = injector.format_turn_text('conv-1', 'hello')
    assert first == 'Memory: fact A\n\nhello'

    # Memory temporarily cleared -> should return raw text and clear cached fingerprint.
    ctx.prefix = ''
    ctx.fingerprint = ''
    second = injector.format_turn_text('conv-1', 'still there?')
    assert second == 'still there?'

    # Same memory re-appears -> must re-inject instead of matching stale fp-1.
    ctx.prefix = 'Memory: fact A'
    ctx.fingerprint = 'fp-1'
    third = injector.format_turn_text('conv-1', 'check again')
    assert third == 'Memory: fact A\n\ncheck again'


def test_wrap_harness_runtime_rolls_back_fingerprint_on_turn_failure():
    ctx = _StubContextService(prefix='Memory: fact A', fingerprint='fp-1')
    injector = HarnessMemoryInjector(ctx)
    seen: list[str] = []
    should_fail = True

    class _FakeRuntime:
        async def run_turn(self, text: str):
            seen.append(text)
            if should_fail:
                raise RuntimeError('transient transport error')
            return {'ok': True}

    runtime = _FakeRuntime()
    wrap_harness_runtime(runtime, injector, 'conv-1')

    with pytest.raises(RuntimeError, match='transient transport error'):
        asyncio.run(runtime.run_turn('first attempt'))

    # Retry after failure must still inject the memory prefix.
    should_fail = False
    asyncio.run(runtime.run_turn('retry attempt'))

    assert seen[0] == 'Memory: fact A\n\nfirst attempt'
    assert seen[1] == 'Memory: fact A\n\nretry attempt'


def test_wrap_harness_runtime_restores_previous_fingerprint_on_revision_failure():
    ctx = _StubContextService(prefix='Memory: v1', fingerprint='fp-1')
    injector = HarnessMemoryInjector(ctx)
    seen: list[str] = []
    fail_next = False

    class _FakeRuntime:
        async def run_turn(self, text: str):
            seen.append(text)
            if fail_next:
                raise asyncio.CancelledError()
            return {'ok': True}

    runtime = _FakeRuntime()
    wrap_harness_runtime(runtime, injector, 'conv-1')

    asyncio.run(runtime.run_turn('turn 1'))
    assert seen[0] == 'Memory: v1\n\nturn 1'

    # Memory updates to v2, but turn 2 is cancelled before completion.
    ctx.prefix = 'Memory: v2'
    ctx.fingerprint = 'fp-2'
    fail_next = True
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runtime.run_turn('turn 2'))

    # Turn 3 must still inject v2 because turn 2 never completed.
    fail_next = False
    asyncio.run(runtime.run_turn('turn 3'))
    assert seen[2] == 'Memory: v2\n\nturn 3'
