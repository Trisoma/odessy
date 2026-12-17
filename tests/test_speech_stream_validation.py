from __future__ import annotations

import pytest

from odessy.runtime.speech import SpeechStream, speech_phrases


@pytest.mark.parametrize("bad_max", [0, -1, -10, 1, True, False, 2.5])
def test_speech_stream_rejects_invalid_max_chars(bad_max: object) -> None:
    with pytest.raises(ValueError, match="max_chars must be at least 2"):
        SpeechStream(lambda _text: None, max_chars=bad_max)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_max", [0, -1, 1, True, False, 2.5])
def test_speech_phrases_rejects_invalid_max_chars(bad_max: object) -> None:
    with pytest.raises(ValueError, match="max_chars must be at least 2"):
        list(speech_phrases("hello world", max_chars=bad_max))  # type: ignore[arg-type]


def test_speech_stream_accepts_minimum_valid_max_chars() -> None:
    emitted: list[str] = []
    stream = SpeechStream(emitted.append, max_chars=2)
    stream.begin()
    stream.feed("abcd")
    stream.end()

    assert emitted == ["ab", "cd"]
