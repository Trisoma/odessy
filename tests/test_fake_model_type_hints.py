"""Regression test for FakeModel.propose type hint resolution."""
from __future__ import annotations

import sys
from typing import Any, Optional, get_type_hints

from odessy.models.fake_model import FakeModel


def test_fake_model_propose_type_hints_resolve() -> None:
    hints = get_type_hints(FakeModel.propose)
    # Python 3.10 adds Optional for a None default when resolving annotations.
    expected = Optional[Any] if sys.version_info < (3, 11) else Any
    assert hints["context"] == expected
