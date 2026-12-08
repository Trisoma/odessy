"""Propose-only model tool for submitting cross-session memory candidates.

This adapter exposes a single operation — ``memory.propose`` — that writes
strictly to ``memory_candidates`` (``status='pending'``). It never creates,
edits, deletes, or approves rows in ``memory_facts``, preserving the human
approval trust boundary.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from ..conversations.store import Conflict, Invalid
from .service import CANDIDATE_KINDS, MAX_TEXT, MemoryService

MEMORY_PROPOSE_TOOL_NAME = 'memory.propose'

MEMORY_PROPOSE_TOOL_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'properties': {
        'text': {
            'type': 'string',
            'minLength': 1,
            'maxLength': MAX_TEXT,
            'description': 'Concise, durable user preference, project fact, or follow-up task.',
        },
        'kind': {
            'type': 'string',
            'enum': list(CANDIDATE_KINDS),
            'default': 'fact',
            'description': 'Category of the proposed memory candidate.',
        },
        'confidence': {
            'type': 'number',
            'minimum': 0.0,
            'maximum': 1.0,
            'default': 0.75,
            'description': 'Estimated confidence that this memory is durable and accurate.',
        },
    },
    'required': ['text'],
    'additionalProperties': False,
}


class MemoryProposeTool:
    """Strictly propose-only tool adapter bound to a live project/conversation scope."""

    name = MEMORY_PROPOSE_TOOL_NAME

    def __init__(
        self,
        memory: MemoryService,
        resolve_scope: Callable[[], tuple[str, str | None]],
    ) -> None:
        self._memory = memory
        self._resolve_scope = resolve_scope

    def definition(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'description': (
                'Propose a durable cross-session memory candidate for human review. '
                'Candidates stay pending until explicitly approved by the user.'
            ),
            'parameters': MEMORY_PROPOSE_TOOL_SCHEMA,
        }

    def execute(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, Mapping):
            raise Invalid('arguments must be an object')
        unknown = set(arguments.keys()) - {'text', 'kind', 'confidence'}
        if unknown:
            raise Invalid(f"Unsupported argument(s): {', '.join(sorted(unknown))}")
        text = arguments.get('text')
        kind = arguments.get('kind', 'fact')
        confidence = arguments.get('confidence', 0.75)

        project_id, conversation_id = self._resolve_scope()
        try:
            candidate = self._memory.propose(
                project_id,
                text,
                kind=kind,
                confidence=confidence,
                conversation_id=conversation_id,
            )
        except Conflict as exc:
            return {
                'status': 'duplicate',
                'message': str(exc),
                'candidate': None,
            }
        return {
            'status': 'pending',
            'candidate': candidate,
        }
