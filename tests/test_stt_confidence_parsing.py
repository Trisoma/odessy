from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from odessy.voice.stt import WhisperCppSTT


@pytest.mark.parametrize("malformed_p", [".", "1.2.3", "..."])
def test_transcribe_ignores_malformed_language_confidence(malformed_p):
    def runner(argv, timeout):
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout="[00:00:00.000 --> 00:00:01.000] hello world\n",
            stderr=f"whisper_full_with_state: auto-detected language: en (p = {malformed_p})\n",
        )

    stt = WhisperCppSTT(whisper_bin="whisper", model_path="model.bin", runner=runner)
    result = stt.transcribe(Path("sample.wav"))

    assert result.status == "ok"
    assert result.text == "hello world"
    assert result.language is None
    assert result.language_confidence is None


def test_transcribe_parses_valid_language_confidence():
    def runner(argv, timeout):
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout="[00:00:00.000 --> 00:00:01.000] hello world\n",
            stderr="whisper_full: auto-detected language: zh (p = 0.985)\n",
        )

    stt = WhisperCppSTT(whisper_bin="whisper", model_path="model.bin", runner=runner)
    result = stt.transcribe(Path("sample.wav"))

    assert result.status == "ok"
    assert result.language == "zh"
    assert result.language_confidence == pytest.approx(0.985)


def test_transcribe_ignores_overflowed_nonfinite_language_confidence():
    huge = "9" * 400
    def runner(argv, timeout):
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout="[00:00:00.000 --> 00:00:01.000] hello world\n",
            stderr=f"whisper_full: auto-detected language: en (p = {huge})\n",
        )

    stt = WhisperCppSTT(whisper_bin="whisper", model_path="model.bin", runner=runner)
    result = stt.transcribe(Path("sample.wav"))

    assert result.status == "ok"
    assert result.text == "hello world"
    assert result.language is None
    assert result.language_confidence is None
