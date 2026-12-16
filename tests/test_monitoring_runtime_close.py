"""Regression tests for RuntimeObservationSink.close() idempotency and timeout draining."""
from __future__ import annotations

import asyncio
import time

from odessy.monitoring.runtime import RuntimeObservationSink


def test_runtime_sink_close_drains_on_timeout_and_is_idempotent():
    async def run():
        async def slow_send(value):
            await asyncio.sleep(10)

        sink = RuntimeObservationSink(slow_send, host_id='host_local', generation='1:local', capacity=10)
        for _ in range(5):
            sink.publish({'prompt_tokens': 1})

        # First close times out after ~2s, cancels worker, and drains remaining queued items.
        await sink.close()
        dropped_after_first = sink.dropped
        assert sink.queue.empty()
        assert sink.task is None
        assert dropped_after_first >= 1

        # Second close must be a fast no-op and must not double-count dropped items.
        start = time.monotonic()
        await sink.close()
        elapsed = time.monotonic() - start
        assert elapsed < 0.5
        assert sink.dropped == dropped_after_first

    asyncio.run(run())
