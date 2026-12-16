"""Regression test for deduplicating updated keys in update_env_values."""
from __future__ import annotations

from pathlib import Path

from odessy.config.config_file import update_env_values


def test_update_env_values_collapses_duplicate_entries_for_updated_key(tmp_path: Path) -> None:
    env_file = tmp_path / "odessy.env"
    env_file.write_text(
        "# header\nFOO=old1\nBAR=keep\nFOO=old2\n",
        encoding="utf-8",
    )

    update_env_values(env_file, {"FOO": "new_value"})

    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert lines == ["# header", "FOO=new_value", "BAR=keep"]
