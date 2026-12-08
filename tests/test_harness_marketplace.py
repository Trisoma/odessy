import io
import json
import tarfile
from pathlib import Path

import pytest

from odessy.runtime_backends.harness.marketplace import (
    CALCULATOR, CALCULATOR_VERSION, Marketplace, MarketplaceError, compatibility,
)
from odessy.runtime_backends.harness.resources import OWN_BUNDLE_PACKAGE, compose_profile


def metadata(**overrides):
    return {"name": CALCULATOR, "version": CALCULATOR_VERSION,
            "dsh": {"bundle": {"patch": "./cordis.patch.yml"}}, **overrides}


def test_browser_panel_reports_exact_gap():
    allowed, reason = compatibility(metadata(dsh={"bundle": {"patch": "x"}, "client": {"platform": "web"}}))
    assert not allowed and "React" in reason and "Flutter" in reason


@pytest.mark.parametrize('extra', [{"dependencies": {"x": "1"}}, {"peerDependencies": {"x": "1"}},
                                    {"scripts": {"install": "anything"}}, {"version": "1.3.0"}])
def test_unreviewed_payload_refused(extra):
    assert not compatibility(metadata(**extra))[0]


def test_browsing_never_creates_profile(tmp_path):
    home = tmp_path / 'never-created'
    market = Marketplace(home=home, read_json=lambda url: metadata())
    assert market.details(CALCULATOR)['installable']
    assert market.inventory()['items'] == []
    assert not home.exists()


@pytest.mark.parametrize('name,kind', [('package/../../escape', tarfile.REGTYPE),
                                        ('package/link', tarfile.SYMTYPE),
                                        ('package/C:bad', tarfile.REGTYPE),
                                        ('package/a\\b', tarfile.REGTYPE)])
def test_unsafe_archive_refused(tmp_path, name, kind):
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode='w:gz') as archive:
        member = tarfile.TarInfo(name)
        member.type = kind
        member.size = 0
        archive.addfile(member, io.BytesIO())
    with pytest.raises(MarketplaceError):
        Marketplace._extract(content.getvalue(), tmp_path / 'output')


def test_disable_preserves_bridge_and_operator_fields(tmp_path):
    market = Marketplace(home=tmp_path)
    compose_profile(market.directory)
    path = market.directory / 'package.json'
    manifest = json.loads(path.read_text())
    from odessy.runtime_backends.harness.marketplace import CALCULATOR_INTEGRITY
    manifest['odessyMarketplace'] = {CALCULATOR: {'version': CALCULATOR_VERSION, 'integrity': CALCULATOR_INTEGRITY}}
    manifest['dsh']['profile']['bundles'].append(CALCULATOR)
    manifest['operator'] = {'keep': True}
    path.write_text(json.dumps(manifest))
    assert not market.set_enabled(CALCULATOR, False)['items'][0]['enabled']
    actual = json.loads(path.read_text())
    assert OWN_BUNDLE_PACKAGE in actual['dsh']['profile']['bundles']
    assert actual['operator'] == {'keep': True}
    with pytest.raises(MarketplaceError):
        market.set_enabled(OWN_BUNDLE_PACKAGE, False)


def test_failed_install_does_not_change_profile(tmp_path, monkeypatch):
    market = Marketplace(home=tmp_path, read_json=lambda _: metadata(dist={'integrity': 'wrong'}))
    compose_profile(market.directory)
    path = market.directory / 'package.json'
    before = path.read_bytes()
    monkeypatch.setattr(market, '_runtime', lambda: None)
    with pytest.raises(MarketplaceError, match='reviewed calculator'):
        market.install(CALCULATOR, CALCULATOR_VERSION)
    assert path.read_bytes() == before


def test_routes_auth_and_strict_mutation():
    from fastapi.testclient import TestClient
    from odessy.application.api import create_app
    app = create_app(lambda: None, token='test-plugin-token')
    with TestClient(app) as client:
        assert client.get('/v1/plugins').status_code == 401
        headers = {'Authorization': 'Bearer test-plugin-token'}
        assert client.get('/v1/plugins', headers=headers).status_code == 200
        assert client.post('/v1/plugins', headers=headers, json={'name': CALCULATOR, 'action': 'disable', 'extra': True}).status_code == 422
        assert client.post('/v1/plugins', headers=headers, json={'name': CALCULATOR, 'action': 'unknown'}).status_code == 400


def test_real_index_metadata_is_read_only_and_preserves_order(tmp_path):
    from odessy.runtime_backends.harness.marketplace import COMMUNITY_INDEX
    calls = []
    def read(url):
        calls.append(url)
        return {'format': 1, 'plugins': [
            {'name': 'dsh-example', 'title': {'en': 'Example'}, 'versions': [
                {'version': '1.0.0', 'source': {'type': 'npm'}},
                {'version': '2.0.0-beta.1', 'source': {'type': 'npm'}}]},
            {'name': 'dsh-second', 'versions': [{'version': '1.0.0', 'source': {'type': 'npm'}}]},
            {'name': 'dsh-other-registry', 'versions': [{'version': '1.0.0', 'source': {'type': 'npm', 'registry': 'https://untrusted.example'}}]},
        ]}
    market = Marketplace(home=tmp_path / 'absent', read_json=read)
    result = market.catalog()
    assert result['source'] == COMMUNITY_INDEX
    assert [p['name'] for p in result['items']] == ['dsh-example', 'dsh-second']
    assert result['items'][0]['version'] == '1.0.0'
    assert market.catalog('Example')['items'][0]['title'] == 'Example'
    assert calls == [COMMUNITY_INDEX]
    assert not market.home.exists()


def test_reviewed_tool_requires_enabled_unchanged_files(tmp_path):
    import hashlib
    from odessy.runtime_backends.harness.marketplace import CALCULATOR_INTEGRITY, reviewed_native_tools
    market = Marketplace(home=tmp_path)
    compose_profile(market.directory)
    plugin = market.directory / 'node_modules' / CALCULATOR
    plugin.mkdir(parents=True)
    payload = json.dumps(metadata()).encode()
    (plugin / 'package.json').write_bytes(payload)
    path = market.directory / 'package.json'
    manifest = json.loads(path.read_text())
    manifest['dsh']['profile']['bundles'].append(CALCULATOR)
    manifest['odessyMarketplace'] = {CALCULATOR: {'version': CALCULATOR_VERSION,
        'integrity': CALCULATOR_INTEGRITY,
        'files': {'package.json': hashlib.sha256(payload).hexdigest()}}}
    path.write_text(json.dumps(manifest))
    assert reviewed_native_tools(market.directory) == frozenset({'calculate'})
    (plugin / 'extra.js').write_text('changed')
    assert not reviewed_native_tools(market.directory)
    (plugin / 'extra.js').unlink()
    market.set_enabled(CALCULATOR, False)
    assert not reviewed_native_tools(market.directory)
    market.set_enabled(CALCULATOR, False)
    (plugin / 'package.json').write_text('{}')
    with pytest.raises(MarketplaceError):
        market.set_enabled(CALCULATOR, True)


def test_staged_runtime_rejection_keeps_active_profile_usable(tmp_path, monkeypatch):
    import base64
    import hashlib
    from types import SimpleNamespace
    from odessy.runtime_backends.harness import marketplace as module
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode='w:gz') as bundle:
        for name, data in {'package.json': json.dumps(metadata()).encode(),
                           'cordis.patch.yml': b'plugins: {}\n'}.items():
            member = tarfile.TarInfo('package/' + name)
            member.size = len(data)
            bundle.addfile(member, io.BytesIO(data))
    data = archive.getvalue()
    integrity = 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode()
    monkeypatch.setattr(module, 'CALCULATOR_INTEGRITY', integrity)
    monkeypatch.setattr(module.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=1))
    market = Marketplace(home=tmp_path, executable='fixture-runtime', fetch=lambda _: data,
        read_json=lambda _: metadata(dist={'integrity': integrity, 'tarball': 'unused'}))
    monkeypatch.setattr(market, '_runtime', lambda: None)
    compose_profile(market.directory)
    active = market.directory / 'package.json'
    before = active.read_bytes()
    with pytest.raises(MarketplaceError, match='rejected the staged'):
        market.install(CALCULATOR, CALCULATOR_VERSION)
    assert active.read_bytes() == before
    assert OWN_BUNDLE_PACKAGE in json.loads(before)['dsh']['profile']['bundles']
    assert not (market.directory / 'node_modules' / CALCULATOR).exists()
