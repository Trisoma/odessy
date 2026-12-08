"""Keep the mandatory CI gate fail-closed when hosted runners cannot complete."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import textwrap

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
REQUIRED = {"python", "python-lint", "sandbox-live", "sandbox-macos", "rust", "pairing", "tool-server"}


def gate(result_overrides=None, *, missing=None, extra=None):
    source = WORKFLOW.read_text(encoding="utf-8").split("\n  ci-gate:\n", 1)[1]
    needs = re.search(r"^    needs: \[(.+)\]$", source, re.MULTILINE)
    required = re.search(r"^          REQUIRED_JOBS: (.+)$", source, re.MULTILINE)
    assert set(needs.group(1).replace(",", " ").split()) == REQUIRED
    assert set(required.group(1).split()) == REQUIRED
    script = source.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    results = {name: {"result": "success"} for name in REQUIRED}
    for name, result in (result_overrides or {}).items():
        results[name] = {"result": result}
    if missing:
        del results[missing]
    if extra:
        results[extra] = {"result": "success"}
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        env={**os.environ, "NEEDS": json.dumps(results), "REQUIRED_JOBS": required.group(1)},
        capture_output=True, text=True, timeout=10,
    )


def test_ci_gate_accepts_only_all_mandatory_successes():
    result = gate()
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("job", sorted(REQUIRED))
@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled", "abandoned"])
def test_ci_gate_rejects_incomplete_or_failed_jobs(job, result):
    checked = gate({job: result})
    assert checked.returncode == 1
    assert f"{job}: {result}; expected success" in checked.stdout


def test_ci_gate_rejects_missing_or_unverified_jobs():
    assert gate(missing="sandbox-macos").returncode == 1
    assert gate(extra="unexpected").returncode == 1


def test_live_macos_enforcement_uses_explicit_standard_intel_runner():
    job = WORKFLOW.read_text(encoding="utf-8").split("\n  sandbox-macos:\n", 1)[1]
    job = job.split("\n  rust:\n", 1)[0]
    assert "runs-on: macos-26-intel" in job
    assert 'ODESSY_SANDBOX_LIVE: "1"' in job
    assert "tests/test_enforcement_live.py" in job
    assert "continue-on-error" not in job
