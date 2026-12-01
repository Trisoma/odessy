"""The public engine alias must hold across every layer, not just selection.

PR-5 introduced ``custom`` as the public name of the built-in engine. The alias
was tested at the contracts/selection layer, but the conversation service — an
exported seam callers can build with their own ``settings`` callback — validated
the raw value against the internal name tuple. That made ``custom`` work through
the composition root (which resolves first) yet fail when the seam was used
directly. These tests lock the alias down end to end.
"""

from __future__ import annotations

import pytest

from odessy.application.conversations import (Invalid, build_service)
from odessy.runtime_backends.contracts import (
    DEFAULT_ENGINE,
    ENGINES,
    normalize_public_engine_name,
    public_engine_name,
)
from odessy.runtime_backends.selection import normalize_engine, resolve_selection


def _settings(engine: str):
    return lambda: {'engine': engine, 'profile': 'current'}


def test_public_alias_round_trips_through_contracts() -> None:
    assert public_engine_name(DEFAULT_ENGINE) == 'custom'
    assert normalize_public_engine_name('custom') == DEFAULT_ENGINE
    # Unknown names pass through untouched so validation reports them, not the alias.
    assert normalize_public_engine_name('harness') == 'harness'
    assert normalize_public_engine_name('bogus') == 'bogus'


def test_selection_accepts_both_names_and_stores_the_internal_one() -> None:
    assert normalize_engine('custom') == DEFAULT_ENGINE
    assert normalize_engine('legacy') == DEFAULT_ENGINE
    assert resolve_selection('custom').engine == DEFAULT_ENGINE
    # The internal tuple never grows; storing "custom" would break continuation.
    assert ENGINES == ('legacy', 'harness')


def test_conversation_service_accepts_the_public_alias(tmp_path) -> None:
    """The exported seam honors the alias even without resolve_selection."""

    service = build_service(path=tmp_path / 'alias.sqlite3', settings=_settings('custom'))
    project_id = service.create_project('Work')['id']
    conversation = service.create(project_id=project_id)

    # The row is stored under the internal name, so historic records and the
    # engine == 'legacy' continuation branches keep working.
    assert conversation['engine'] == DEFAULT_ENGINE
    assert service.get(conversation['id'])['engine'] == DEFAULT_ENGINE
    assert service.store.get(conversation['id'])['engine'] == DEFAULT_ENGINE


def test_conversation_service_rejects_a_true_unknown_engine(tmp_path) -> None:
    """Resolving the alias must not widen the accepted set to arbitrary names."""

    service = build_service(path=tmp_path / 'unknown.sqlite3', settings=_settings('bogus'))
    project_id = service.create_project('Work')['id']
    with pytest.raises(Invalid, match='Configured engine is not supported'):
        service.create(project_id=project_id)


def test_continuation_kind_sees_the_internal_name(tmp_path) -> None:
    """A record created via the alias is still classified as continuable."""

    service = build_service(path=tmp_path / 'continuation.sqlite3',
                            settings=_settings('custom'), continuation=lambda _: None)
    project_id = service.create_project('Work')['id']
    conversation = service.create(project_id=project_id)
    assert conversation['continuation'] == 'continuable'
    assert service.continuation_kind(DEFAULT_ENGINE) == 'continuable'
