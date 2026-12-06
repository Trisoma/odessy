"""Tests for declarative participant strengths/cost_tier and coordinator capability routing."""
from __future__ import annotations

import pytest

from odessy.collaboration.config import (
    CollaborationConfig,
    CollaborationSettings,
    ParticipantProfile,
    load_config,
    save_config,
)
from odessy.collaboration.context import (
    collaboration_scope,
    coordinator_instructions,
    participant_capability_summary,
)
from odessy.collaboration.participants import CollaborationService


def test_strengths_and_cost_tier_roundtrip_and_validation(tmp_path):
    path = tmp_path / 'collaboration.toml'
    config = CollaborationConfig(
        settings=CollaborationSettings(enabled=True, automatic=True),
        participants={
            'claude': ParticipantProfile(
                name='claude',
                adapter='claude_code',
                capabilities=('consult', 'delegate'),
                allowed_modes=('advice', 'patch'),
                strengths=('architecture', 'code_review'),
                cost_tier='high',
                workspace='/secret/path/should/not/leak',
            ),
            'codex': ParticipantProfile(
                name='codex',
                adapter='codex',
                capabilities=('delegate',),
                allowed_modes=('patch',),
                strengths=('fast_patch', 'test_fix'),
                cost_tier='low',
            ),
        },
    )
    save_config(config, path=path)
    loaded = load_config(path=path)
    assert loaded.participants['claude'].strengths == ('architecture', 'code_review')
    assert loaded.participants['claude'].cost_tier == 'high'
    assert loaded.participants['codex'].strengths == ('fast_patch', 'test_fix')
    assert loaded.participants['codex'].cost_tier == 'low'

    with pytest.raises(ValueError, match='cost_tier'):
        ParticipantProfile(name='bad', adapter='codex', cost_tier='extreme')


def test_coordinator_instructions_includes_safe_capability_roster():
    config = CollaborationConfig(
        settings=CollaborationSettings(enabled=True, automatic=True),
        participants={
            'claude': ParticipantProfile(
                name='claude',
                adapter='claude_code',
                capabilities=('consult', 'delegate'),
                allowed_modes=('advice', 'patch'),
                strengths=('architecture', 'code_review'),
                cost_tier='high',
                workspace='/private/repo/path',
                credential_env='ANTHROPIC_API_KEY',
            ),
        },
    )
    service = CollaborationService(config)
    with collaboration_scope(service):
        text = coordinator_instructions()
    assert 'Configured participants:' in text
    assert 'claude (adapter=claude_code' in text
    assert 'strengths=[architecture,code_review]' in text
    assert 'cost=high' in text
    # Never leak local workspace paths or credential env names into prompt instructions
    assert '/private/repo/path' not in text
    assert 'ANTHROPIC_API_KEY' not in text
    assert participant_capability_summary({}) == ''
