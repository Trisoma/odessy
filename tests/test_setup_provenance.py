from __future__ import annotations

import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import warnings
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'verify_setup_provenance.py'
REVISION = '1' * 40
DEPENDENCIES = ('pyproject.toml', 'services/monitoring/go.mod',
                'services/monitoring/go.sum', 'native/odessy-link/Cargo.lock')


def sha(data):
    return hashlib.sha256(data).hexdigest()


class TestSetupProvenance(unittest.TestCase):
    def setUp(self):
        base = self._temp()
        self.root = base / 'checkout'
        self.archive = base / 'setup.zip'
        self.receipt = base / 'setup.provenance.json'
        for name in DEPENDENCIES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        self.metadata = {
            'source_revision': REVISION,
            'dependency_inputs': {name: sha(name.encode()) for name in DEPENDENCIES},
            'payload_files': {'install.py': sha(b'installer')},
        }
        self._zip([('install.py', b'installer')])
        self._receipt()

    def _temp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def _zip(self, members, context=None):
        if context is None:
            context = {'files': self.metadata['payload_files']}
        with zipfile.ZipFile(self.archive, 'w') as payload:
            for name, content in members:
                payload.writestr(name, content)
            payload.writestr('setup-context.json', json.dumps(context))
        self.metadata['artifact'] = {'name': self.archive.name, 'sha256': sha(self.archive.read_bytes())}

    def _receipt(self):
        self.receipt.write_text(json.dumps(self.metadata), encoding='utf-8')

    def _run(self, revision=REVISION, archive=None):
        return subprocess.run([
            sys.executable, str(SCRIPT), '--receipt', str(self.receipt),
            '--archive', str(archive or self.archive), '--revision', revision,
            '--root', str(self.root),
        ], text=True, capture_output=True, timeout=10, check=False)

    def _fails(self, reason, **kwargs):
        result = self._run(**kwargs)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(reason, result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_valid(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Verified setup provenance', result.stdout)

    def test_wrong_revision(self):
        self._fails('source revision', revision='2' * 40)

    def test_wrong_basename(self):
        self._fails('basename', archive=self.archive.with_name('other.zip'))

    def test_wrong_digest(self):
        self.archive.write_bytes(self.archive.read_bytes() + b'extra')
        self._fails('ZIP SHA-256')

    def test_changed_dependency(self):
        (self.root / 'pyproject.toml').write_bytes(b'different')
        self._fails('dependency input digest mismatch: pyproject.toml')

    def test_missing_dependency(self):
        (self.root / 'pyproject.toml').unlink()
        self._fails('pyproject.toml')

    def test_omitted_dependency(self):
        del self.metadata['dependency_inputs']['pyproject.toml']
        self._receipt()
        self._fails('dependency input inventory')

    def test_receipt_cannot_add_dependency(self):
        self.metadata['dependency_inputs']['other.toml'] = '0' * 64
        self._receipt()
        self._fails('dependency input inventory')

    def test_bad_receipt(self):
        self.receipt.write_text('{', encoding='utf-8')
        self._fails('Setup provenance verification failed')
        self.receipt.unlink()
        self._fails('Setup provenance verification failed')

    def test_wrong_zip_inventory(self):
        self._zip([('another.txt', b'unlisted')])
        self._receipt()
        self._fails('ZIP member inventory')

    def test_wrong_member_digest(self):
        self._zip([('install.py', b'different')])
        self._receipt()
        self._fails("ZIP member digest mismatch: 'install.py'")

    def test_inconsistent_internal_manifest(self):
        self._zip([('install.py', b'installer')], {'files': {}})
        self._receipt()
        self._fails('setup-context.json file digests')

    def test_duplicate_zip_member(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            self._zip([('install.py', b'installer'), ('install.py', b'installer')])
        self._receipt()
        self._fails('duplicate or case-colliding')

    def test_non_regular_member(self):
        symlink = zipfile.ZipInfo('install.py')
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        self._zip([(symlink, b'installer')])
        self._receipt()
        self._fails('not a regular file')


if __name__ == '__main__':
    unittest.main()
