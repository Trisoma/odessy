"""Regression tests for paired.probe malformed JSON and boolean grant_revision rejection."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from odessy.tools.paired import (
    PairedConfigError,
    PairedHost,
    PairedTrustError,
    paired_host,
    probe,
)


@pytest.mark.parametrize('stdout', ['[]', 'null', '"error"', '{"peers": "not-a-list"}'])
def test_probe_fails_closed_on_malformed_json_shape(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
) -> None:
    binary = tmp_path / 'odessy-link'
    binary.write_text('', encoding='utf-8')
    host = PairedHost(alias='laptop', binary=binary)

    def _fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr='')

    monkeypatch.setattr(subprocess, 'run', _fake_run)

    result = probe(host)

    assert result['ok'] is False
    assert isinstance(result['detail'], str) and result['detail']


def test_probe_ignores_non_dict_peer_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binary = tmp_path / 'odessy-link'
    binary.write_text('', encoding='utf-8')
    host = PairedHost(alias='laptop', binary=binary)

    def _fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout='{"grant_revision": 2, "peers": [null, "bad", {"alias": "laptop", "fingerprint_sha256": "abc", "capability_mcp": true}]}',
            stderr='',
        )

    monkeypatch.setattr(subprocess, 'run', _fake_run)

    result = probe(host)

    assert result['ok'] is True
    assert result['configured_alias_present'] is True
    assert result['fingerprint_sha256'] == 'abc'


def test_paired_host_and_preflight_reject_boolean_grant_revision(tmp_path: Path) -> None:
    binary = tmp_path / 'odessy-link'
    binary.write_text('', encoding='utf-8')

    with pytest.raises(PairedConfigError, match='fingerprint and revision'):
        paired_host(
            {'ODESSY_PAIRED_HOST': 'laptop', 'ODESSY_LINK_BIN': str(binary)},
            prober=lambda _host: {
                'ok': True,
                'configured_alias_present': True,
                'fingerprint_sha256': 'abc',
                'grant_revision': True,
            },
        )

    host = PairedHost(alias='laptop', binary=binary, enrolled_fingerprint='abc', grant_revision=1)
    server = host.server()
    server = type(server)(
        host=host,
        config=server.config,
        prober=lambda _host: {
            'ok': True,
            'configured_alias_present': True,
            'capability_mcp': True,
            'fingerprint_sha256': 'abc',
            'grant_revision': True,
        },
    )
    with pytest.raises(PairedTrustError, match='permission revision changed'):
        server.preflight()
