from __future__ import annotations

from odessy.voice import timing


def test_public_preserves_zero_capture_end_and_stt_done(monkeypatch):
    ticks = iter([-1.0, 0.0, 0.25, 0.5, 0.75])
    monkeypatch.setattr(timing.time, "monotonic", lambda: next(ticks))

    vt = timing.VoiceTiming().begin("turn-zero-capture")
    vt.mark_capture_end()
    vt.mark_stt_done()
    vt.mark_first_text()
    vt.mark_first_audio()

    snap = vt.public()
    assert snap["capture_ms"] == 1000.0
    assert snap["stt_ms"] == 250.0
    assert snap["first_text_ms"] == 250.0
    assert snap["first_audio_ms"] == 250.0


def test_public_preserves_zero_stt_done_for_first_text(monkeypatch):
    ticks = iter([-2.0, -1.0, 0.0, 0.4])
    monkeypatch.setattr(timing.time, "monotonic", lambda: next(ticks))

    vt = timing.VoiceTiming().begin("turn-zero-stt")
    vt.mark_capture_end()
    vt.mark_stt_done()
    vt.mark_first_text()

    snap = vt.public()
    assert snap["capture_ms"] == 1000.0
    assert snap["stt_ms"] == 1000.0
    assert snap["first_text_ms"] == 400.0
