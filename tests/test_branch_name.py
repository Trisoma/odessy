import os
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_branch_name.py'


class BranchNameTest(unittest.TestCase):
    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, '-B', str(SCRIPT), *args],
                              env=env, capture_output=True, text=True, check=False)

    def test_accepts_change_type_and_scope(self):
        for name in ('fix/ssh-lab-connection', 'chore/agent-context-audit',
                     'feat/local-hybrid-retrieval', 'release/v0.5.0-beta'):
            with self.subTest(name=name):
                self.assertEqual(self.cli('--branch', name).returncode, 0)

    def test_rejects_agent_prefix_and_invalid_scope(self):
        for name in ('codex/agent-context-audit', 'claude/test', 'gemini/review', 'fix/',
                     'fix', 'fix/another/scope', 'fix/not a branch', 'fix/index.lock', 'fix/this..one'):
            with self.subTest(name=name):
                outcome = self.cli('--branch', name)
                self.assertEqual(outcome.returncode, 1)
                self.assertIn('fix/ssh-lab-connection', outcome.stderr)

    def test_pull_request_uses_head_ref_and_fails_if_missing(self):
        env = {**os.environ, 'GITHUB_REF_NAME': 'develop', 'GITHUB_HEAD_REF': 'docs/commands'}
        self.assertEqual(self.cli('--pull-request', env=env).returncode, 0)
        env.pop('GITHUB_HEAD_REF')
        self.assertEqual(self.cli('--pull-request', env=env).returncode, 1)


if __name__ == '__main__':
    unittest.main()
