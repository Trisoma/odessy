"""Fold noisy delegated CLI job events into voice-friendly, rate-limited milestones."""
from __future__ import annotations

import time
from collections.abc import Iterable
from typing import Any, Callable, Mapping

from odessy.authority.redaction import redact_text

_START_STATUSES = frozenset({'queued', 'running'})
_TERMINAL_STATUSES = frozenset({'completed', 'failed', 'cancelled', 'needs_attention'})
MAX_MILESTONE_CHARS = 180


def _normalize_changed_files(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (bytes, bytearray, Mapping)) or not isinstance(raw, Iterable):
        return []
    return [str(p) for p in raw]


def summarize_job_event(event: Mapping[str, Any]) -> str:
    """Build a short, redacted, voice-friendly summary for a delegated job event."""
    participant = redact_text(str(event.get('participant') or 'agent')).strip() or 'agent'
    mode = redact_text(str(event.get('mode') or 'advice')).strip() or 'advice'
    status = str(event.get('status') or '').strip()
    changed = _normalize_changed_files(event.get('changed_files'))

    if status in _START_STATUSES:
        return f'{participant} started {mode} task.'
    if status == 'completed':
        if mode == 'patch' and changed:
            noun = 'file' if len(changed) == 1 else 'files'
            return f'{participant} finished patch ({len(changed)} {noun} changed); ready to review and apply.'
        return f'{participant} finished {mode} task.'
    if status == 'needs_attention':
        return f'{participant} needs attention before continuing.'
    if status == 'cancelled':
        return f'{participant} task was cancelled.'
    if status == 'failed':
        return f'{participant} task failed.'
    note = redact_text(str(event.get('message') or event.get('milestone') or '')).strip()
    if note:
        return f'{participant}: {note[:MAX_MILESTONE_CHARS]}'
    return f'{participant} update ({status or "in_progress"}).'


class ProgressFold:
    """Rate-limited folding of raw job updates into high-signal milestone events.

    Lifecycle transitions (``started`` and terminal states) always emit once per
    ``job_id``; intermediate ``milestone`` updates are throttled by
    ``min_interval_seconds`` so high-frequency CLI stdout never floods voice
    announcements or desktop notifications.
    """

    def __init__(
        self,
        *,
        min_interval_seconds: float = 5.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._min_interval = max(0.0, float(min_interval_seconds))
        self._clock = clock or time.monotonic
        self._started: set[str] = set()
        self._finished: set[str] = set()
        self._last_milestone_at: dict[str, float] = {}

    def fold(self, event: Mapping[str, Any]) -> dict[str, Any] | None:
        if not isinstance(event, Mapping):
            return None
        job_id = str(event.get('job_id') or event.get('id') or '').strip()
        status = str(event.get('status') or '').strip()
        if not job_id or not status or job_id in self._finished:
            return None
        participant = redact_text(str(event.get('participant') or 'agent')).strip() or 'agent'
        mode = str(event.get('mode') or 'advice')
        changed_files = _normalize_changed_files(event.get('changed_files'))

        if status in _START_STATUSES:
            if job_id not in self._started:
                self._started.add(job_id)
                self._last_milestone_at[job_id] = self._clock()
                return {
                    'kind': 'started',
                    'job_id': job_id,
                    'participant': participant,
                    'mode': mode,
                    'status': status,
                    'changed_files': changed_files,
                    'spoken_summary': summarize_job_event(event),
                }
            # Optional intermediate milestone attached to a running update
            note = redact_text(str(event.get('milestone') or event.get('message') or '')).strip()
            if not note:
                return None
            now = self._clock()
            last = self._last_milestone_at.get(job_id, -1e9)
            if now - last < self._min_interval:
                return None
            self._last_milestone_at[job_id] = now
            return {
                'kind': 'milestone',
                'job_id': job_id,
                'participant': participant,
                'mode': mode,
                'status': status,
                'changed_files': changed_files,
                'spoken_summary': f'{participant}: {note[:MAX_MILESTONE_CHARS]}',
            }

        if status in _TERMINAL_STATUSES:
            if job_id in self._finished:
                return None
            self._finished.add(job_id)
            kind = 'needs_attention' if status == 'needs_attention' else 'completed'
            return {
                'kind': kind,
                'job_id': job_id,
                'participant': participant,
                'mode': mode,
                'status': status,
                'changed_files': changed_files,
                'spoken_summary': summarize_job_event(event),
            }
        return None
