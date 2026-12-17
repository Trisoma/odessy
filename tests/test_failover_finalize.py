"""Regression tests for FailoverModel.finalize_observations on minimal adapters."""
from __future__ import annotations

from odessy.models.cloud_model import CloudUnavailableError
from odessy.models.failover import FailoverModel
from odessy.runtime.types import FinalResponse


class _DownPrimary:
    model = "primary"

    def propose(self, user_text: str, *, context=None):
        raise CloudUnavailableError("provider unavailable")


class _MinimalFallback:
    model = "minimal-local"

    def propose(self, user_text: str, *, context=None):
        return FinalResponse("fallback answer")


class _TrackingFallback:
    model = "tracking-local"

    def __init__(self) -> None:
        self.finalized: list[object] = []

    def propose(self, user_text: str, *, context=None):
        return FinalResponse("fallback answer")

    def finalize_observations(self, observations) -> None:
        self.finalized.append(observations)


def test_failover_finalize_observations_skips_when_active_lacks_method() -> None:
    model = FailoverModel(
        [("openai", _DownPrimary()), ("local", _MinimalFallback())],
        announce=lambda _: None,
    )
    assert model.propose("hello") == FinalResponse("fallback answer")
    # Must not raise AttributeError when active fallback has no finalize_observations.
    model.finalize_observations([])


def test_failover_finalize_observations_delegates_when_supported() -> None:
    fallback = _TrackingFallback()
    model = FailoverModel(
        [("openai", _DownPrimary()), ("local", fallback)],
        announce=lambda _: None,
    )
    assert model.propose("hello") == FinalResponse("fallback answer")
    marker = ["obs-1"]
    model.finalize_observations(marker)
    assert fallback.finalized == [marker]
