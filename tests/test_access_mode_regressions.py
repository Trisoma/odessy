"""Regression tests for AccessModeService grant-minting race and parameter validation."""
from __future__ import annotations

import math

import pytest

from odessy.application.access_modes import AccessModeService
from odessy.application.agent_basics import BasicsDependencies, ReviewInput


class _Controller:
    def __init__(self, engine: str = 'legacy') -> None:
        self.engine = engine


def _make_review(
    session_id: str = 's1',
    *,
    revision: int | bool = 1,
    fingerprint: str = 'fp-1',
) -> ReviewInput:
    return ReviewInput(
        session_id=session_id,
        service_instance_id='instance-1',
        mode_revision=revision,  # type: ignore[arg-type]
        operation='filesystem.write',
        fingerprint=fingerprint,
        decision='confirm',
        rule='workspace_write',
        risk='medium',
        scopes=('authorization',),
        scope_authorized=True,
        current_binding=True,
        content_bound_review=True,
    )


@pytest.mark.parametrize(
    'bad_ttl',
    [True, False, float('nan'), float('inf'), float('-inf'), 0, -1.0, '60'],
)
def test_init_rejects_invalid_grant_ttl(bad_ttl):
    deps = BasicsDependencies('instance-1', lambda sid: _Controller())
    with pytest.raises(ValueError, match='grant_ttl'):
        AccessModeService(deps, grant_ttl=bad_ttl)  # type: ignore[arg-type]


@pytest.mark.parametrize('bad_max_records', [True, False, 0, -5, 1.5, '10'])
def test_init_rejects_invalid_max_records(bad_max_records):
    deps = BasicsDependencies('instance-1', lambda sid: _Controller())
    with pytest.raises(ValueError, match='max_records'):
        AccessModeService(deps, max_records=bad_max_records)  # type: ignore[arg-type]


def test_concurrent_set_mode_during_review_does_not_mint_stale_grant():
    """A mode change racing between review()'s revision check and _record() must fail closed."""
    live = {'s1': _Controller()}
    deps = BasicsDependencies('instance-1', lambda sid: live[sid])
    service_holder: dict[str, AccessModeService] = {}
    trigger = {'armed': False}

    def resolve_scope(sid: str, _controller):
        if trigger['armed']:
            trigger['armed'] = False
            # Simulate a concurrent mode downgrade (auto -> ask) during review().
            service_holder['svc'].set_mode(
                sid,
                mode='ask',
                expected_revision=1,
                service_instance_id='instance-1',
            )
        return {'workspace_id': 'ws-1', 'target_id': 'local-laptop'}

    svc = AccessModeService(deps, resolve_scope=resolve_scope)
    service_holder['svc'] = svc
    svc.set_mode('s1', mode='auto', expected_revision=0, service_instance_id='instance-1')

    trigger['armed'] = True
    result = svc.review(_make_review(revision=1))

    assert result.outcome == 'ask'
    assert 'changed' in result.reason
    assert svc._grants == {}
    assert svc.validate(result, _make_review(revision=2)) is False


def test_concurrent_close_during_review_does_not_recreate_state_or_mint_grant():
    """Closing a session while review() is in flight must not re-create state or mint a grant."""
    live = {'s1': _Controller()}
    deps = BasicsDependencies('instance-1', lambda sid: live[sid])
    service_holder: dict[str, AccessModeService] = {}
    trigger = {'armed': False}

    def resolve_scope(sid: str, _controller):
        if trigger['armed']:
            trigger['armed'] = False
            service_holder['svc'].close(sid)
        return {'workspace_id': 'ws-1', 'target_id': 'local-laptop'}

    svc = AccessModeService(deps, resolve_scope=resolve_scope)
    service_holder['svc'] = svc
    svc.set_mode('s1', mode='auto', expected_revision=0, service_instance_id='instance-1')

    trigger['armed'] = True
    result = svc.review(_make_review(revision=1))

    assert result.outcome == 'ask'
    assert svc._grants == {}
    assert 's1' not in tuple(svc.sessions())


def test_bool_mode_revision_is_rejected_in_review_and_validate():
    live = {'s1': _Controller()}
    deps = BasicsDependencies('instance-1', lambda sid: live[sid])
    svc = AccessModeService(
        deps,
        resolve_scope=lambda _sid, _c: {'workspace_id': 'ws-1', 'target_id': 'local-laptop'},
    )
    svc.set_mode('s1', mode='auto', expected_revision=0, service_instance_id='instance-1')

    # True == 1 in Python, but bool must never match integer revision 1.
    bool_req = _make_review(revision=True)
    res = svc.review(bool_req)
    assert res.outcome == 'ask'

    valid_req = _make_review(revision=1)
    approved = svc.review(valid_req)
    assert approved.outcome == 'approve'
    assert svc.validate(approved, bool_req) is False
    # Valid grant should still succeed for the real int revision.
    assert svc.validate(approved, valid_req) is True
    assert math.isfinite(svc._grant_ttl)
