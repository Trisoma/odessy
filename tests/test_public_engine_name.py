"""The built-in engine has a public name without renaming stored sessions."""

from __future__ import annotations

import pytest

from odessy.runtime_backends.contracts import (
    DEFAULT_ENGINE,
    ENGINES,
    public_engine_name,
    normalize_public_engine_name,
)
from odessy.runtime_backends.selection import (
    normalize_engine,
    resolve_selection,
    RuntimeSelectionError,
)


def test_public_name_maps_the_builtin_engine_only() -> None:
    assert public_engine_name("legacy") == "custom"
    assert public_engine_name("harness") == "harness"
    assert public_engine_name("unknown") == "unknown"


def test_public_name_maps_back_only_to_the_builtin() -> None:
    assert normalize_public_engine_name("custom") == "legacy"
    assert normalize_public_engine_name("harness") == "harness"
    assert normalize_public_engine_name("legacy") == "legacy"


def test_both_names_normalize_to_the_same_internal_name() -> None:
    assert normalize_engine("custom") == DEFAULT_ENGINE
    assert normalize_engine("legacy") == DEFAULT_ENGINE
    assert normalize_engine(" CUSTOM ") == DEFAULT_ENGINE


def test_selection_from_the_public_name_still_builds_the_builtin() -> None:
    assert resolve_selection("custom").engine == DEFAULT_ENGINE
    assert resolve_selection("legacy").engine == DEFAULT_ENGINE


def test_public_name_does_not_expand_the_internal_engine_list() -> None:
    # Storing "custom" in a record would break continuation; the internal list
    # stays exactly as it was, and the alias is resolved before validation.
    assert ENGINES == ("legacy", "harness")
    with pytest.raises(RuntimeSelectionError):
        normalize_engine("custom-engine")
