"""Bound the job data allowed to enter a conversation result item."""
from __future__ import annotations

import re
from typing import Any, Mapping

from odessy.authority.redaction import redact_text

TERMINAL_STATES = frozenset({'completed', 'failed', 'cancelled', 'needs_attention'})
STATES = TERMINAL_STATES | {'queued', 'running', 'cancelling'}
RESULT_CHARS = 2400
_ID = re.compile(r'[0-9a-f]{32}')
_SECRET = re.compile(r'(?i)(bearer\s+|(?:api[_-]?key|token|password)\s*[=:]\s*)[^\s,;]+')


def project_job_event(data: Mapping[str, Any], *, conversation_id: str,
                      session_id: str | None) -> dict[str, Any] | None:
    origin = data.get('origin')
    if (data.get('type') != 'collaboration.job' or data.get('background') is not True
            or session_id is None or not isinstance(origin, Mapping)
            or origin.get('session_id') != session_id
            or origin.get('conversation_id') != conversation_id):
        return None
    job_id, turn_id = data.get('job_id'), origin.get('turn_id')
    state, revision = data.get('state'), data.get('revision')
    if (not all(isinstance(value, str) and _ID.fullmatch(value) for value in (job_id, turn_id))
            or not isinstance(state, str) or state not in STATES
            or type(revision) is not int or not 1 <= revision < 2**53):
        return None
    if data.get('remote_state_unknown') is True and state == 'completed':
        state = 'needs_attention'
    text = _public_result(data.get('result')) if state == 'completed' else ''
    return {'job_id': job_id, 'turn_id': turn_id, 'session_id': session_id,
            'state': state, 'revision': revision, 'text': text}


def _public_result(value: Any) -> str:
    """Bound the already-extracted worker answer before storing it.

    JobManager owns worker-protocol extraction. Projection only applies the
    conversation boundary: redaction, whitespace trimming and the storage cap.
    """
    if not isinstance(value, str):
        return ''
    # JobManager's unknown-output fallback can still carry raw CLI envelopes.
    # Reject those, but do not extract or reinterpret their contents here.
    if re.search(r'^\s*\{[^\n]*"(?:type|item)"\s*:', value, re.MULTILINE):
        return ''
    safe = _SECRET.sub(r'\1[REDACTED]', redact_text(value.strip()))
    return safe[:RESULT_CHARS]


def spoken_result(text: str) -> str:
    """Speak at most a short finding; full details stay in the original chat."""
    text = re.split(r'(?<=[.!?。！？])\s+', text, maxsplit=1)[0]
    if len(text) > 180:
        text = text[:177].rsplit(' ', 1)[0] + '…'
    return f'Background task completed. {text}'
