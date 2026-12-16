"""Regression tests for harness pin verification edge cases."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import pytest

from odessy.runtime_backends.contracts import RuntimeUnavailable
from odessy.runtime_backends.harness import pin


def test_verify_version_rejects_empty_command_with_runtime_unavailable() -> None:
    with pytest.raises(RuntimeUnavailable) as caught:
        pin.verify_version((), env={})
    assert caught.value.public()["reason"] == "no executable command was configured"


def test_verify_version_reports_pinned_artifact_when_matching_custom_expected_sha256(
    tmp_path: Path,
) -> None:
    script = tmp_path / "fake_harness.py"
    script.write_text("print('deepseek-harness 0.2.1-rc.2')\n", encoding="utf-8")
    exe_path = Path(sys.executable)
    expected_sha256 = hashlib.sha256(exe_path.read_bytes()).hexdigest()

    identity = pin.verify_version(
        (str(exe_path), str(script)),
        "0.2.1-rc.2",
        env={"PATH": os.environ.get("PATH", "")},
        expected_sha256=expected_sha256,
    )
    assert identity["sha256"] == expected_sha256
    assert identity["artifact"] == "pinned"
