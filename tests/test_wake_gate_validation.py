from __future__ import annotations

import math

import pytest

from odessy.voice.wake import WakeGate


@pytest.mark.parametrize("bad_frame_ms", [0, -1, -80, True, False, 1.5])
def test_wake_gate_rejects_invalid_frame_ms(bad_frame_ms: object) -> None:
    with pytest.raises(ValueError, match="frame_ms"):
        WakeGate(frame_ms=bad_frame_ms)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_debounce", [-1, True, False, 10.5])
def test_wake_gate_rejects_invalid_debounce_ms(bad_debounce: object) -> None:
    with pytest.raises(ValueError, match="debounce"):
        WakeGate(debounce_ms=bad_debounce)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_threshold", [0.0, -0.5, 1.1, math.nan, True, False])
def test_wake_gate_rejects_invalid_threshold(bad_threshold: object) -> None:
    with pytest.raises(ValueError, match="threshold"):
        WakeGate(threshold=bad_threshold)  # type: ignore[arg-type]


def test_wake_gate_accepts_valid_configuration() -> None:
    gate = WakeGate(threshold=0.5, debounce_ms=1000, frame_ms=80)
    assert gate.debounce_frames == 12
    assert gate.accepts(0.6, frames_since_activation=None) is True
    assert gate.accepts(0.6, frames_since_activation=11) is False
    assert gate.accepts(0.6, frames_since_activation=12) is True
