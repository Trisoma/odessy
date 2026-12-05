"""Optional combined authority/target/job contract smoke with the Dec 5 worktree."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_dec5_approval_and_result_use_same_persisted_job():
    source=os.environ.get('ODESSY_DEC5_SOURCE')
    if not source:
        pytest.skip('Set ODESSY_DEC5_SOURCE to the Dec 5 checkout for the opt-in contract smoke')
    fixture=Path(__file__).parent/'fixtures/device_job_dec5_smoke.py'
    result=subprocess.run([sys.executable,str(fixture),'--dec5-source',source],
                           capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    receipt=json.loads(result.stdout.strip().splitlines()[-1])
    assert receipt['approval_smoke_passed'] and receipt['fixture_bridge_only']
    assert receipt['job']['state']=='completed'
    assert receipt['job']['id'] in receipt['reply']
