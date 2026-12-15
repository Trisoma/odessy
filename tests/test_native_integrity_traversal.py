from __future__ import annotations

import hashlib
import json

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
