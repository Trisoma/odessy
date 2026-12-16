from __future__ import annotations

import pytest

from odessy.voice.segmentation import SegmenterConfig, UtteranceSegmenter


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_utterance_ms": 0},
        {"max_utterance_ms": -100},
        {"max_utterance_ms": True},
        {"speech_start_timeout_ms": 0},
        {"speech_start_timeout_ms": -100},
        {"speech_start_timeout_ms": False},
        {"frame_ms": True},
        {"silence_end_ms": True},
        {"min_speech_ms": False},
    ],
)
def test_segmenter_config_rejects_invalid_bounds(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        SegmenterConfig(**kwargs)  # type: ignore[arg-type]


def test_first_speech_frame_respects_max_utterance_ms() -> None:
    segmenter = UtteranceSegmenter(
        SegmenterConfig(frame_ms=32, min_speech_ms=32, max_utterance_ms=32)
    )
    assert segmenter.push(b"\x01\x02", is_speech=True) == "ended"
    assert segmenter.speech_ms == 32

    too_short = UtteranceSegmenter(
        SegmenterConfig(frame_ms=32, min_speech_ms=64, max_utterance_ms=32)
    )
    assert too_short.push(b"\x01\x02", is_speech=True) == "no_speech"
