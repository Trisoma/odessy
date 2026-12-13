"""Regression test for FakeModel.propose type hint resolution."""
from __future__ import annotations

from typing import Any, get_type_hints

from odessy.models.fake_model import FakeModel


def test_fake_model_propose_type_hints_resolve() -> None:
    hints = get_type_hints(FakeModel.propose)
    assert hints["context"] is Any
