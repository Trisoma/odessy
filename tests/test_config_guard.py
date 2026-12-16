from __future__ import annotations

from pathlib import Path

import pytest

from odessy.config.guard import ConfigGuard, reset_guard


@pytest.fixture(autouse=True)
def _reset():
    reset_guard()
    yield
    reset_guard()


def test_config_guard_expands_tilde_paths_when_fingerprinting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    cfg = tmp_path / "sandbox.toml"
    cfg.write_text("mode = 'read-only'\n", encoding="utf-8")

    guard = ConfigGuard([Path("~/sandbox.toml")])
    assert guard.changed() is None

    cfg.write_text("mode = 'workspace-write'\n", encoding="utf-8")
    message = guard.changed()
    assert message is not None
    assert "sandbox.toml" in message


def test_config_guard_does_not_raise_key_error_after_reset_guard(tmp_path: Path) -> None:
    cfg = tmp_path / "commands.toml"
    cfg.write_text("allow = []\n", encoding="utf-8")

    guard = ConfigGuard([cfg])
    reset_guard()

    assert guard.changed() is None
    cfg.write_text("allow = ['ls']\n", encoding="utf-8")
    assert guard.changed() is not None
