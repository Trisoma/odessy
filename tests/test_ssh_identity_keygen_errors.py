from __future__ import annotations

import base64
import hashlib
import subprocess
from types import SimpleNamespace

import pytest

from odessy.ssh import identity as identity_mod
from odessy.ssh.identity import SshError, SshHost, read_identity


def _host() -> SshHost:
    return SshHost(
        alias="devbox",
        hostname="devbox.example",
        user="alice",
        known_host_files=("/tmp/known_hosts",),
    )


def test_read_identity_wraps_second_keygen_timeout_as_ssh_error(monkeypatch) -> None:
    blob = b"ssh-ed25519-test-key"
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    calls = 0

    def fake_run(args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return SimpleNamespace(returncode=0, stdout=f"256 ED25519 SHA256:{digest} devbox.example\n", stderr="")
        raise subprocess.TimeoutExpired(args, timeout=10)

    monkeypatch.setattr(identity_mod.subprocess, "run", fake_run)
    with pytest.raises(SshError) as exc_info:
        read_identity(_host())
    assert exc_info.value.code == "SSH_NOT_AVAILABLE"


def test_read_identity_ignores_nonzero_second_keygen_stdout(monkeypatch) -> None:
    blob = b"ssh-ed25519-test-key"
    encoded = base64.b64encode(blob).decode()
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    calls = 0

    def fake_run(args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return SimpleNamespace(returncode=0, stdout=f"256 ED25519 SHA256:{digest} devbox.example\n", stderr="")
        if calls == 2:
            return SimpleNamespace(returncode=1, stdout=f"@revoked devbox.example ssh-ed25519 {encoded}\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="OpenSSH_9.6\n")

    monkeypatch.setattr(identity_mod.subprocess, "run", fake_run)
    result = read_identity(_host())
    assert result.fingerprints == (("ed25519", f"SHA256:{digest}"),)
    assert result.public_keys == ()
