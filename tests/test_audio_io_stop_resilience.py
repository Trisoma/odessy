from __future__ import annotations

import subprocess

from odessy.voice.audio_io import CommandAudioIO


class _FakeProcess:
    def __init__(
        self,
        *,
        terminate_error: Exception | None = None,
        kill_error: Exception | None = None,
        wait_errors: list[Exception | None] | None = None,
    ) -> None:
        self.terminate_error = terminate_error
        self.kill_error = kill_error
        self.wait_errors = list(wait_errors or [None])
        self.terminated = False
        self.killed = False
        self.wait_calls = 0

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True
        if self.terminate_error is not None:
            raise self.terminate_error

    def kill(self):
        self.killed = True
        if self.kill_error is not None:
            raise self.kill_error

    def wait(self, timeout=None):
        self.wait_calls += 1
        err = self.wait_errors.pop(0) if self.wait_errors else None
        if err is not None:
            raise err
        return 0


def test_stop_continues_when_terminate_raises_process_lookup_error():
    io = CommandAudioIO()
    exited_race = _FakeProcess(terminate_error=ProcessLookupError("already exited"))
    survivor = _FakeProcess()
    io._processes[id(exited_race)] = exited_race
    io._processes[id(survivor)] = survivor

    io.stop()

    assert exited_race.terminated is True
    assert survivor.terminated is True
    assert survivor.wait_calls == 1


def test_stop_continues_when_post_kill_wait_times_out_or_kill_raises():
    io = CommandAudioIO()
    stubborn = _FakeProcess(
        wait_errors=[
            subprocess.TimeoutExpired(cmd="arecord", timeout=1),
            subprocess.TimeoutExpired(cmd="arecord", timeout=1),
        ]
    )
    vanished_before_kill = _FakeProcess(
        kill_error=ProcessLookupError("gone before kill"),
        wait_errors=[subprocess.TimeoutExpired(cmd="aplay", timeout=1)],
    )
    survivor = _FakeProcess()
    io._processes[id(stubborn)] = stubborn
    io._processes[id(vanished_before_kill)] = vanished_before_kill
    io._processes[id(survivor)] = survivor

    io.stop()

    assert stubborn.terminated is True
    assert stubborn.killed is True
    assert vanished_before_kill.killed is True
    assert survivor.terminated is True
    assert survivor.wait_calls == 1
