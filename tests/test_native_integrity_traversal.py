from __future__ import annotations

import errno
import hashlib
import json
from pathlib import Path

import pytest

from odessy.execution.native_integrity import (
    locked_package_version,
    verify_receipt_hashes,
)


def test_verify_receipt_hashes_rejects_traversal_and_absolute_paths(tmp_path):
    base = tmp_path / "pkg"
    base.mkdir()
    outside = tmp_path / "outside.node"
    outside.write_bytes(b"outside")
    digest = hashlib.sha256(b"outside").hexdigest()

    ok, failed = verify_receipt_hashes([{"path": "../outside.node", "sha256": digest}], base)
    assert ok is False
    assert failed == ("../outside.node",)

    ok, failed = verify_receipt_hashes([{"path": str(outside), "sha256": digest}], base)
    assert ok is False
    assert failed == (str(outside),)

    ok, failed = verify_receipt_hashes([{"path": "bad\x00path", "sha256": digest}], base)
    assert ok is False
    assert failed == ("bad\x00path",)


def test_locked_package_version_rejects_traversal_and_absolute_package_names(tmp_path):
    node_modules = tmp_path / "node_modules"
    node_modules.mkdir()
    outside_pkg = tmp_path / "evil"
    outside_pkg.mkdir()
    (outside_pkg / "package.json").write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")

    assert locked_package_version(node_modules, "../evil") is None
    assert locked_package_version(node_modules, str(outside_pkg)) is None
    assert locked_package_version(node_modules, "") is None

    scoped = node_modules / "@scope" / "pkg"
    scoped.mkdir(parents=True)
    (scoped / "package.json").write_text(json.dumps({"version": "2.0.0"}), encoding="utf-8")
    assert locked_package_version(node_modules, "@scope/pkg") == "2.0.0"

@pytest.mark.parametrize("lookup", ["receipt", "package"])
@pytest.mark.parametrize("failure_at", ["base", "candidate"])
def test_resolution_loop_errors_fail_closed(tmp_path, monkeypatch, lookup, failure_at):
    base = tmp_path / "base"
    base.mkdir()
    relative = "native.node" if lookup == "receipt" else "pkg"
    failing_path = base if failure_at == "base" else base / relative
    original = Path.resolve

    def resolve(path, *args, **kwargs):
        if path == failing_path:
            raise RuntimeError("synthetic symlink loop")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    if lookup == "receipt":
        assert verify_receipt_hashes([{"path": relative, "sha256": "0" * 64}], base) == (False, (relative,))
    else:
        assert locked_package_version(base, relative) is None


def _symlink_or_skip(link, target):
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except NotImplementedError:
        pytest.skip("Symlinks are not supported on this host")
    except OSError as error:
        if error.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS, errno.ENOTSUP) or getattr(error, "winerror", None) == 1314:
            pytest.skip(f"Cannot create symlinks on this host: {type(error).__name__}")
        raise


@pytest.mark.parametrize("external", [False, True])
def test_receipt_file_symlink_must_stay_within_base(tmp_path, external):
    base = tmp_path / "base"
    base.mkdir()
    target = (tmp_path if external else base) / "real.node"
    target.write_bytes(b"native fixture")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    _symlink_or_skip(base / "native.node", target)
    ok, failed = verify_receipt_hashes([{"path": "native.node", "sha256": digest}], base)
    assert ok is (not external)
    assert failed == (("native.node",) if external else ())


@pytest.mark.parametrize("package", ["pkg", "@scope/pkg"])
@pytest.mark.parametrize("external", [False, True])
def test_package_directory_symlink_must_stay_within_modules(tmp_path, package, external):
    base = tmp_path / "node_modules"
    base.mkdir()
    target = (tmp_path if external else base) / "real-package"
    target.mkdir()
    (target / "package.json").write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")
    link = base / package
    link.parent.mkdir(parents=True, exist_ok=True)
    _symlink_or_skip(link, target)
    assert locked_package_version(base, package) == (None if external else "1.2.3")


@pytest.mark.parametrize("package", ["pkg", "@scope/pkg"])
@pytest.mark.parametrize("external", [False, True])
def test_package_manifest_symlink_must_stay_within_modules(tmp_path, package, external):
    base = tmp_path / "node_modules"
    package_dir = base / package
    package_dir.mkdir(parents=True)
    target = (tmp_path if external else base) / "real-manifest.json"
    target.write_text(json.dumps({"version": "1.2.3"}), encoding="utf-8")
    _symlink_or_skip(package_dir / "package.json", target)
    assert locked_package_version(base, package) == (None if external else "1.2.3")


@pytest.mark.parametrize("lookup", ["receipt", "package"])
def test_actual_symlink_loop_fails_closed(tmp_path, lookup):
    base = tmp_path / "base"
    base.mkdir()
    link = base / "loop"
    _symlink_or_skip(link, link)
    if lookup == "receipt":
        assert verify_receipt_hashes([{"path": "loop", "sha256": "0" * 64}], base) == (False, ("loop",))
    else:
        assert locked_package_version(base, "loop") is None
