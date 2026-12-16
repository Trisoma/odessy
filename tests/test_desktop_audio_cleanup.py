from __future__ import annotations

import asyncio

import pytest

from odessy.voice import native_audio
from odessy.voice.config import VoiceConfig
from odessy.voice.desktop_audio import DesktopAudio


def test_start_closes_and_clears_stream_when_stream_start_fails(monkeypatch):
    closed = []

    class FailingStream:
        def start(self):
            raise RuntimeError("device busy")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(native_audio, "prepare_device", lambda *a, **kw: None)
    monkeypatch.setattr(native_audio, "recorder", lambda *a, **kw: FailingStream())

    async def run():
        audio = DesktopAudio(VoiceConfig("", "", "", "", settling_ms=0))
        try:
            with pytest.raises(RuntimeError, match="device busy"):
                await audio.start()
            assert audio.stream is None
            assert audio.reader is None
            assert closed == [True]
        finally:
            await audio.close()

    asyncio.run(run())


def test_stop_reader_drains_and_clears_reader_even_when_stream_close_raises():
    class FlakyStream:
        def close(self):
            raise OSError("already closed")

    async def run():
        audio = DesktopAudio(VoiceConfig("", "", "", "", settling_ms=0))
        try:
            audio.stream = FlakyStream()
            drained = False

            async def fake_reader():
                nonlocal drained
                drained = True

            audio.reader = asyncio.create_task(fake_reader())
            with pytest.raises(OSError, match="already closed"):
                await audio._stop_reader()
            assert drained is True
            assert audio.stream is None
            assert audio.reader is None
        finally:
            await audio.close()

    asyncio.run(run())
