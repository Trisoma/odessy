"""Harness-engine cross-session memory injection with revision-based caching.

Harness engines maintain their own multi-turn conversation history, so re-injecting
unchanged memory facts on every turn wastes tokens and churns the prompt.
:class:`HarnessMemoryInjector` injects approved memory facts on the first turn
and whenever the approved memory fingerprint (fact IDs + revisions) changes.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)

HARNESS_MEMORY_MAX_CHARS = 4000


class HarnessMemoryInjector:
    """Tracks injected memory fingerprints per conversation and wraps Harness prompts."""

    def __init__(self, context_service: Any, *, max_chars: int = HARNESS_MEMORY_MAX_CHARS) -> None:
        self.context_service = context_service
        self.max_chars = max_chars
        self._fingerprints: dict[str, str] = {}

    def format_turn_text(self, conversation_id: str, user_text: str) -> str:
        """Return ``user_text`` prefixed with approved memory when first seen or changed."""
        if not conversation_id or not isinstance(user_text, str) or not user_text.strip():
            return user_text
        prepared = self.context_service.prepare_memory_prefix(
            conversation_id,
            query=user_text,
            max_chars=self.max_chars,
        )
        prefix = prepared.get('prefix') or ''
        fingerprint = prepared.get('fingerprint') or ''
        if not prefix or not fingerprint:
            self._fingerprints.pop(conversation_id, None)
            return user_text
        if self._fingerprints.get(conversation_id) == fingerprint:
            return user_text
        self._fingerprints[conversation_id] = fingerprint
        return f'{prefix}\n\n{user_text}'

    def invalidate(self, conversation_id: str) -> None:
        self._fingerprints.pop(conversation_id, None)


def wrap_harness_runtime(runtime: Any, injector: HarnessMemoryInjector, conversation_id: str) -> None:
    """Wrap ``runtime.run_turn`` idempotently to inject approved cross-session memory."""
    if runtime is None or getattr(runtime, '_odessy_memory_wrapped', False):
        return
    original_run_turn = getattr(runtime, 'run_turn', None)
    if original_run_turn is None:
        return

    async def _run_turn_with_memory(text: str, *args: Any, **kwargs: Any) -> Any:
        previous_fingerprint = injector._fingerprints.get(conversation_id)
        injected = False
        try:
            prompt = await asyncio.to_thread(injector.format_turn_text, conversation_id, text)
            injected = prompt != text
        except Exception:
            logger.warning(
                'Harness memory injection failed for conversation %s; proceeding without memory prefix',
                conversation_id,
                exc_info=True,
            )
            prompt = text
        try:
            return await original_run_turn(prompt, *args, **kwargs)
        except BaseException:
            if injected:
                if previous_fingerprint is None:
                    injector.invalidate(conversation_id)
                else:
                    injector._fingerprints[conversation_id] = previous_fingerprint
            raise

    runtime.run_turn = _run_turn_with_memory
    runtime._odessy_memory_wrapped = True
