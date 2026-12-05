"""Shared filtering for events invalidated by recorded undo events."""
from __future__ import annotations

import json
from typing import Any, Mapping, Sequence


def invalidated_sequence_ranges(events: Sequence[Mapping[str, Any]]) -> list[tuple[int, int]]:
    """Return inclusive (start, through) sequence ranges invalidated by undo events."""
    ranges: list[tuple[int, int]] = []
    for row in events:
        if row.get('kind') != 'undo':
            continue
        payload = row.get('payload')
        if payload is None and 'payload_json' in row:
            try:
                payload = json.loads(row['payload_json'])
            except (ValueError, TypeError):
                continue
        if not isinstance(payload, Mapping):
            continue
        through = payload.get('invalidates_through_sequence')
        if isinstance(through, bool) or not isinstance(through, int):
            continue
        start = payload.get('invalidates_from_sequence', 0)
        if isinstance(start, bool) or not isinstance(start, int):
            start = 0
        ranges.append((min(start, through), through))
    return ranges


def filter_undone_events(events: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, Any], ...]:
    """Exclude events whose sequence falls inside any recorded undo range."""
    ranges = invalidated_sequence_ranges(events)
    if not ranges:
        return tuple(events)
    return tuple(
        event for event in events
        if not any(lo <= event['sequence'] <= hi for lo, hi in ranges)
    )
