"""Regression tests for rejecting boolean confidence values in parse_llm_candidates."""
from __future__ import annotations

import json

from odessy.application.memory.extractor import parse_llm_candidates


def test_parse_llm_candidates_rejects_bool_confidence() -> None:
    raw = json.dumps({
        'candidates': [
            {'text': 'Always run pytest before pushing changes', 'kind': 'preference', 'confidence': True},
            {'text': 'Default branch is develop for this repo', 'kind': 'fact', 'confidence': False},
            {'text': 'We use FastAPI for the local server', 'kind': 'fact', 'confidence': 0.85},
        ],
    })

    parsed = parse_llm_candidates(raw, min_confidence=0.0)

    assert len(parsed) == 1
    assert parsed[0].text == 'We use FastAPI for the local server'
    assert parsed[0].confidence == 0.85
