from __future__ import annotations

import signal
from types import SimpleNamespace

from odessy.execution import limits as limits_mod
from odessy.execution.limits import ResourceLimits, exceeded_limit, posix_preexec


def test_from_arguments_returns_none_for_non_mapping_values() -> None:
    assert ResourceLimits.from_arguments("invalid") is None  # type: ignore[arg-type]
    assert ResourceLimits.from_arguments(["memory_mb"]) is None  # type: ignore[arg-type]
    assert ResourceLimits.from_arguments(123) is None  # type: ignore[arg-type]


def test_to_arguments_excludes_negative_and_zero_values() -> None:
    lim = ResourceLimits(memory_mb=-1, processes=0, file_size_mb=512, cpu_seconds=-5)
    assert lim.to_arguments() == {"file_size_mb": 512}


def test_posix_preexec_ignores_negative_limits() -> None:
    lim = ResourceLimits(memory_mb=-1, processes=None, file_size_mb=-10, cpu_seconds=-5)
    assert posix_preexec(lim) is None


def test_exceeded_limit_does_not_misclassify_exit_127_when_sigxcpu_absent(monkeypatch) -> None:
    monkeypatch.setattr(limits_mod, "signal", SimpleNamespace())
    assert exceeded_limit(127) is None
    assert exceeded_limit(1) is None


def test_exceeded_limit_still_detects_sigxcpu_and_sigxfsz() -> None:
    sigxcpu = getattr(signal, "SIGXCPU", None)
    sigxfsz = getattr(signal, "SIGXFSZ", None)
    if sigxcpu is not None:
        assert exceeded_limit(-sigxcpu) == "cpu_seconds"
        assert exceeded_limit(128 + sigxcpu) == "cpu_seconds"
    if sigxfsz is not None:
        assert exceeded_limit(-sigxfsz) == "file_size_mb"
        assert exceeded_limit(128 + sigxfsz) == "file_size_mb"
