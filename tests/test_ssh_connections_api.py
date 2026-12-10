"""The Connect computer application actions: aliases, review, test, save, remove."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from odessy.application.api import create_app
from odessy.application.ssh_connections import SshConnectionError, SshConnections
from odessy.monitoring.settings import MonitoringSettings


class FakeMonitor:
    def __init__(self):
        self.settings = MonitoringSettings(
            enabled=True, host_ids=(), binary='monitor', link_binary='',
            ssh_alias='', ssh_host_id='', ssh_monitoring=False, ssh_binary='fixture-ssh')
        self.reconfigured = None

    async def reconfigure(self, settings):
        self.settings = settings
        self.reconfigured = settings


def identity():
    return {
        'alias': 'jetson', 'hostname': '192.0.2.10', 'user': 'tester',
        'port': 22, 'endpoint': '192.0.2.10', 'known': True,
        'known_fingerprints': ['SHA256:known'],
        'discovered_fingerprints': ['SHA256:known'],
        'changed': False, 'discovery': 'ssh-keyscan (unauthenticated)',
        'known_error': '', 'discover_error': '',
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    config = tmp_path / 'odessy.env'
    monkeypatch.setenv('ODESSY_CONFIG_FILE', str(config))
    monkeypatch.setattr('odessy.application.ssh_connections.list_aliases',
                        lambda _path: ('jetson', 'other'))
    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias',
                        lambda alias, **_kwargs: {**identity(), 'alias': alias})
    monkeypatch.setattr('odessy.application.ssh_connections.resolve_host',
                        lambda *_args, **_kwargs: object())
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
                        lambda *_args, **_kwargs: {
                            'ok': True, 'code': 'SSH_OK', 'message': '', 'elapsed_ms': 12.0})
    return config


def test_target_actions_save_and_remove(tmp_path, env):
    monitor = FakeMonitor()

    async def run():
        manager = SshConnections(monitor)
        aliases = await manager.aliases()
        assert [row['alias'] for row in aliases['aliases']] == ['jetson', 'other']
        reviewed = await manager.inspect('jetson')
        assert reviewed['identity']['known'] is True
        tested = await manager.test('jetson')
        assert tested['test']['ok'] is True
        saved = await manager.save('jetson', 'Jetson')
        assert saved['target']['alias'] == 'jetson'
        assert monitor.settings.ssh_host_id in monitor.settings.host_ids
        assert env.exists() and 'ODESSY_SSH_ALIAS=jetson' in env.read_text()
        removed = await manager.remove()
        assert removed['removed'] is True
        assert 'revoke' in removed['message']
        assert 'ODESSY_SSH_ALIAS' not in env.read_text()

    asyncio.run(run())


def test_remote_name_only_replaces_unlabelled_direct_target(env, monkeypatch):
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
        lambda *a, **kw: {'ok': True, 'hostname': 'ubuntu-jetson'})
    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias',
        lambda alias, **kw: {**identity(), 'alias': alias,
                            'hostname': 'other.example.test' if alias == 'my-server' else '192.0.2.10'})
    async def run():
        manager = SshConnections(FakeMonitor())
        direct = await manager.connect('user@192.0.2.10')
        assert direct['target']['display_name'] == 'ubuntu-jetson'
        alias = await manager.connect('my-server')
        assert alias['target']['display_name'] == 'my-server'
        custom = await manager.save('user@192.0.2.10', 'My chosen name')
        assert custom['target']['display_name'] == 'My chosen name'
    asyncio.run(run())


def test_unknown_and_changed_hosts_are_refused_before_save(monkeypatch, env):
    monitor = FakeMonitor()
    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias',
                        lambda alias, **_kwargs: {
                            **identity(), 'alias': alias, 'known': False,
                            'known_fingerprints': [], 'changed': False,
                            'discovered_fingerprints': ['SHA256:new']})

    async def run():
        manager = SshConnections(monitor)
        with pytest.raises(SshConnectionError) as unknown:
            await manager.test('jetson')
        assert unknown.value.status == 409
        with pytest.raises(SshConnectionError):
            await manager.save('jetson')

    asyncio.run(run())

    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias',
                        lambda alias, **_kwargs: {
                            **identity(), 'alias': alias, 'changed': True,
                            'discovered_fingerprints': ['SHA256:new']})
    async def changed():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).test('jetson')
        assert error.value.status == 409
    asyncio.run(changed())


def test_api_requires_auth_and_exposes_target(env):
    monitor = FakeMonitor()

    async def run():
        app = create_app(lambda: None, token='secret', monitoring=monitor)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://test') as client:
            assert (await client.get('/v1/ssh/aliases')).status_code == 401
            headers = {'Authorization': 'Bearer secret'}
            aliases = await client.get('/v1/ssh/aliases', headers=headers)
            assert aliases.status_code == 200
            assert aliases.json()['aliases'][0]['alias'] == 'jetson'
            target = await client.post('/v1/ssh/target', headers=headers,
                                       json={'alias': 'jetson'})
            assert target.status_code == 200, target.text
            assert target.json()['target']['alias'] == 'jetson'
            current = await client.get('/v1/ssh/target', headers=headers)
            assert current.json()['target']['host_id'].startswith('host_')
            host_id = current.json()['target']['host_id']
            wrong = await client.delete('/v1/ssh/target/host_wrong', headers=headers)
            assert wrong.status_code == 409
            assert monitor.settings.ssh_host_id == host_id
            path = f'/v1/ssh/target/{host_id}'
            assert (await client.delete(path)).status_code == 401
            removed = await client.delete(path, headers=headers)
            assert removed.status_code == 200
            assert removed.json()['removed'] is True
            assert not monitor.settings.ssh_host_id

    asyncio.run(run())

def test_failed_login_is_not_saved(monkeypatch, env):
    monitor = FakeMonitor()
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
                        lambda *_args, **_kwargs: {
                            'ok': False, 'code': 'SSH_AUTH_FAILED',
                            'message': 'Permission denied', 'elapsed_ms': 3.0})

    async def run():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).save('jetson')
        assert error.value.status == 409
        assert monitor.reconfigured is None
        assert not env.exists()

    asyncio.run(run())

def test_save_rejects_newline_display_name_before_runtime_or_file_change(env):
    monitor = FakeMonitor()

    async def run():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).save("jetson", "ok\nODESSY_SSH_COMPUTER=off")
        assert error.value.status == 400
        assert monitor.reconfigured is None
        assert not env.exists()

    asyncio.run(run())


def test_save_restores_previous_config_when_reconfigure_fails(env):
    class FailingOnce(FakeMonitor):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        async def reconfigure(self, settings):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("startup failed")
            await super().reconfigure(settings)

    monitor = FailingOnce()
    monitor.settings = MonitoringSettings(
        enabled=True, host_ids=(), binary="monitor", link_binary="",
        ssh_alias="old", ssh_host_id="host_" + "c" * 64,
        ssh_monitoring=False)
    env.write_text("ODESSY_SSH_ALIAS=old\nODESSY_SSH_COMPUTER=on\n", encoding="utf-8")

    async def run():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).save("jetson", "Jetson")
        assert error.value.status == 503
        assert "previous target" in str(error.value).lower()
        assert env.read_text(encoding="utf-8") == "ODESSY_SSH_ALIAS=old\nODESSY_SSH_COMPUTER=on\n"
        assert monitor.settings.ssh_alias == "old"

    asyncio.run(run())


def test_save_does_not_reconfigure_when_config_write_fails(env, monkeypatch):
    monitor = FakeMonitor()
    monkeypatch.setattr("odessy.application.ssh_connections.update_env_values",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")))

    async def run():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).save("jetson")
        assert error.value.status == 503
        assert monitor.reconfigured is None
        assert not env.exists()

    asyncio.run(run())

def test_concurrent_target_saves_are_serialized(env):
    class SerialMonitor(FakeMonitor):
        def __init__(self):
            super().__init__()
            self.active = 0
            self.max_active = 0
            self.calls = 0

        async def reconfigure(self, settings):
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0.02)
            await super().reconfigure(settings)
            self.active -= 1

    monitor = SerialMonitor()

    async def run():
        manager = SshConnections(monitor)
        await asyncio.gather(manager.save("jetson"), manager.save("other"))
        assert monitor.calls == 2
        assert monitor.max_active == 1
        assert monitor.settings.ssh_alias == "other"

    asyncio.run(run())

def test_remove_restores_target_when_reconfigure_fails(env):
    class FailingOnce(FakeMonitor):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        async def reconfigure(self, settings):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("stop failed")
            await super().reconfigure(settings)

    monitor = FailingOnce()
    monitor.settings = MonitoringSettings(
        enabled=True, host_ids=("host_" + "c" * 64,), binary="monitor",
        link_binary="", ssh_alias="old", ssh_host_id="host_" + "c" * 64,
        ssh_monitoring=True)
    env.write_text("ODESSY_SSH_ALIAS=old\nODESSY_SSH_COMPUTER=on\n", encoding="utf-8")

    async def run():
        with pytest.raises(SshConnectionError) as error:
            await SshConnections(monitor).remove()
        assert error.value.status == 503
        assert env.read_text(encoding="utf-8") == "ODESSY_SSH_ALIAS=old\nODESSY_SSH_COMPUTER=on\n"
        assert monitor.settings.ssh_alias == "old"

    asyncio.run(run())


@pytest.mark.parametrize('paired', [False, True])
def test_replacing_target_then_removing_preserves_only_paired_hosts(env, paired):
    from dataclasses import replace
    monitor = FakeMonitor()
    link = env.parent / 'link'
    link.write_bytes(b'fixture')
    monitor.settings = replace(monitor.settings, host_ids=('paired-host',) if paired else (),
                               link_binary=str(link) if paired else '')

    async def run():
        manager = SshConnections(monitor)
        await manager.save('jetson')
        await manager.save('other')
        assert manager.host_id('jetson') not in monitor.settings.host_ids
        assert monitor.settings.host_ids == (('paired-host',) if paired else ()) + (manager.host_id('other'),)
        await manager.remove()
        assert monitor.settings.host_ids == (('paired-host',) if paired else ())
        assert monitor.settings.enabled is paired
        assert monitor.settings.ssh_alias == ''
    asyncio.run(run())


def test_cancelled_mutation_keeps_lock_until_runtime_settles(env):
    async def run():
        monitor = FakeMonitor()
        manager = SshConnections(monitor)
        entered, release = asyncio.Event(), asyncio.Event()
        async def reconfigure(settings):
            entered.set()
            await release.wait()
            monitor.settings = settings
        monitor.reconfigure = reconfigure
        task = asyncio.create_task(manager.save('jetson'))
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        assert manager._lock.locked()
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not manager._lock.locked()
        assert monitor.settings.ssh_alias == 'jetson'
    asyncio.run(run())


def test_password_save_rollback_removal_and_no_disk_secret(env, tmp_path):
    from dataclasses import replace
    monitor = FakeMonitor()
    helper = tmp_path / 'odessy-monitor.exe'
    helper.write_bytes(b'fixture helper, never run')
    monitor.settings = replace(monitor.settings, binary=str(helper))

    async def run():
        manager = SshConnections(monitor)
        await manager.save('tester@192.0.2.10', password='fixture-password')
        lease = monitor.ssh_password_lease
        assert lease.password == 'fixture-password'
        assert 'fixture-password' not in env.read_text()
        assert lease.token not in env.read_text()
        await manager.remove()
        assert lease.password == ''
        assert monitor.ssh_password_lease is None
    asyncio.run(run())


def test_password_failed_transition_restores_old_lease(env, tmp_path):
    from dataclasses import replace
    monitor = FakeMonitor()
    helper = tmp_path / 'monitor.exe'
    helper.write_bytes(b'fixture')
    monitor.settings = replace(monitor.settings, binary=str(helper))
    async def run():
        manager = SshConnections(monitor)
        await manager.save('jetson', password='old-fixture-password')
        old = monitor.ssh_password_lease
        original = monitor.reconfigure
        once = True
        async def failing(settings):
            nonlocal once
            if once:
                once = False
                raise RuntimeError('fixture startup failed')
            await original(settings)
        monitor.reconfigure = failing
        try:
            with pytest.raises(SshConnectionError):
                await manager.save('other', password='new-fixture-password')
            assert monitor.ssh_password_lease is old and old.password
        finally:
            manager.close()
        assert old.password == ''
    asyncio.run(run())


def test_github_probe_remains_structured_and_never_saved(monkeypatch, env):
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
        lambda *args, **kwargs: {'ok': False, 'authenticated': True, 'code': 'SSH_NO_SHELL',
                                'message': 'Git only; no shell', 'elapsed_ms': 1})
    async def run():
        manager = SshConnections(FakeMonitor())
        assert (await manager.test('github.com'))['test']['code'] == 'SSH_NO_SHELL'
        with pytest.raises(SshConnectionError, match='Git only'):
            await manager.save('github.com')
        assert not env.exists()
    asyncio.run(run())


def test_temporary_connect_uses_port_without_touching_configuration(env, monkeypatch):
    from dataclasses import replace
    monitor = FakeMonitor()
    monitor.settings = replace(monitor.settings, host_ids=('host_paired',))
    env.write_bytes(b'# unrelated settings\r\nVOICE=on\r\n')
    before = env.read_bytes()
    calls = []
    def inspect(target, **kwargs):
        calls.append(('inspect', target, kwargs.get('port')))
        return {**identity(), 'alias': target, 'port': kwargs['port']}
    def resolve(target, **kwargs):
        calls.append(('resolve', target, kwargs.get('port')))
        return object()
    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias', inspect)
    monkeypatch.setattr('odessy.application.ssh_connections.resolve_host', resolve)
    def forbidden(*args, **kwargs):
        pytest.fail('temporary connection accessed persistent configuration')
    for name in ('read_env_text', 'update_env_values', 'restore_env_text'):
        monkeypatch.setattr('odessy.application.ssh_connections.' + name, forbidden)
    async def run():
        manager = SshConnections(monitor)
        result = await manager.connect('tester@192.0.2.10', port=2222)
        assert result['connected'] and result['target']['temporary']
        assert result['target']['port'] == monitor.settings.ssh_port == 2222
        first_id = monitor.settings.ssh_host_id
        await manager.connect('tester@192.0.2.10', port=2223)
        assert monitor.settings.ssh_host_id != first_id
        assert 'host_paired' in monitor.settings.host_ids
        await manager.remove()
        assert monitor.settings.host_ids == ('host_paired', first_id)
        await manager.remove(expected_host_id=first_id)
        assert monitor.settings.host_ids == ('host_paired',)
        assert not monitor.settings.ssh_alias
        assert SshConnections(FakeMonitor()).target()['target'] is None
        assert MonitoringSettings.from_env({}).ssh_alias == ''
    asyncio.run(run())
    assert calls[:2] == [('inspect', 'tester@192.0.2.10', 2222), ('resolve', 'tester@192.0.2.10', 2222)]
    assert env.read_bytes() == before


def test_temporary_blank_password_does_not_reuse_old_password(env, tmp_path, monkeypatch):
    from dataclasses import replace
    helper = tmp_path / 'monitor.exe'
    helper.write_bytes(b'fixture')
    monitor = FakeMonitor()
    monitor.settings = replace(monitor.settings, binary=str(helper))
    credentials = []
    def probe(*args, **kwargs):
        credentials.append(kwargs.get('password_lease'))
        return {'ok': True, 'code': 'SSH_OK'}
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection', probe)
    async def run():
        manager = SshConnections(monitor)
        try:
            result = await manager.connect('jetson', password='fixture-secret')
            old = monitor.ssh_password_lease
            assert old.active and 'fixture-secret' not in json.dumps(result)
            await manager.connect('jetson')
            assert credentials == [old, None]
            assert not old.active
            assert monitor.ssh_password_lease is None
            assert monitor.settings.ssh_authentication == 'agent'
        finally:
            manager.close()
    asyncio.run(run())
    assert not env.exists()


def test_temporary_failure_keeps_old_target_and_closes_candidate(env, tmp_path, monkeypatch):
    from dataclasses import replace
    from odessy.ssh.password import PasswordLease
    monitor = FakeMonitor()
    helper = tmp_path / 'monitor.exe'
    helper.write_bytes(b'fixture')
    monitor.settings = replace(monitor.settings, binary=str(helper))
    leases = []
    def lease(password):
        value = PasswordLease(password)
        leases.append(value)
        return value
    monkeypatch.setattr('odessy.application.ssh_connections.PasswordLease', lease)
    async def run():
        manager = SshConnections(monitor)
        try:
            await manager.connect('jetson', password='old-secret')
            previous = monitor.settings
            original = monitor.reconfigure
            async def failing(settings):
                if settings.ssh_alias == 'other':
                    monitor.settings = settings
                    raise RuntimeError('fixture startup failed')
                await original(settings)
            monitor.reconfigure = failing
            with pytest.raises(SshConnectionError, match='previous target was restored'):
                await manager.connect('other', password='new-secret')
            assert monitor.settings == previous
            assert monitor.ssh_password_lease is leases[0]
            assert leases[0].active and not leases[1].active
            monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
                lambda *a, **kw: {'ok': False, 'code': 'SSH_AUTH_FAILED'})
            failed = await manager.connect('other', password='bad-secret')
            assert failed['connected'] is False
            assert monitor.settings == previous
            assert not leases[2].active
        finally:
            manager.close()
    asyncio.run(run())
    assert not env.exists()


def test_temporary_cancel_settles_then_disposes_password_on_disconnect(env, tmp_path):
    from dataclasses import replace
    monitor = FakeMonitor()
    helper = tmp_path / 'monitor.exe'
    helper.write_bytes(b'fixture')
    monitor.settings = replace(monitor.settings, binary=str(helper))
    async def run():
        manager = SshConnections(monitor)
        entered, release = asyncio.Event(), asyncio.Event()
        original = monitor.reconfigure
        async def delayed(settings):
            entered.set()
            await release.wait()
            await original(settings)
        monitor.reconfigure = delayed
        task = asyncio.create_task(manager.connect('jetson', password='fixture-secret'))
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        assert manager._lock.locked()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        lease = monitor.ssh_password_lease
        assert lease.active and monitor.settings.ssh_temporary
        await manager.remove()
        assert not lease.active and not manager._lock.locked()
    asyncio.run(run())


def test_connect_route_auth_validation_and_no_disk_state(env):
    async def run():
        monitor = FakeMonitor()
        app = create_app(lambda: None, token='secret', monitoring=monitor)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            assert (await client.post('/v1/ssh/connect', json={'target': 'jetson'})).status_code == 401
            headers = {'Authorization': 'Bearer secret'}
            for body in ({'target': 'jetson', 'port': True}, {'target': 'jetson', 'port': 0},
                         {'target': 'jetson', 'port': 65536}, {'target': '-oProxyCommand=evil'},
                         {'target': 'jetson', 'password': 'bad\nvalue'}, {'target': 'jetson', 'remember': True}):
                response = await client.post('/v1/ssh/connect', json=body, headers=headers)
                assert response.status_code == 400, response.text
            response = await client.post('/v1/ssh/connect', json={'target': 'tester@192.0.2.10', 'port': 2222}, headers=headers)
            assert response.status_code == 200, response.text
            assert response.json()['target']['temporary'] is True
            assert response.json()['target']['port'] == 2222
            assert not env.exists()
            await client.delete('/v1/ssh/target', headers=headers)
            assert not env.exists()
    asyncio.run(run())


def test_probe_never_borrows_a_replacement_targets_password(env, tmp_path, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    monitor = FakeMonitor()
    monitor.settings = replace(monitor.settings, ssh_alias='jetson', ssh_monitoring=True,
                               binary=str(tmp_path / 'helper'))
    (tmp_path / 'helper').write_bytes(b'fixture')
    captured = []
    manager = SshConnections(monitor)
    async def inspect(alias, **kwargs):
        monitor.settings = replace(monitor.settings, ssh_alias='other')
        monitor.ssh_password_lease = SimpleNamespace(password='other-target-secret')
        return {'identity': identity()}
    manager.inspect = inspect
    monkeypatch.setattr('odessy.application.ssh_connections.probe_connection',
                        lambda *a, **kw: captured.append(kw) or {'ok': True})
    asyncio.run(manager.test('jetson'))
    assert 'password_lease' not in captured[0]


def test_legacy_save_does_not_reuse_nondefault_port_password(env, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    monitor = FakeMonitor()
    monitor.settings = replace(monitor.settings, ssh_alias='jetson', ssh_port=2222)
    old = SimpleNamespace(close=lambda: None)
    monitor.ssh_password_lease = old
    manager = SshConnections(monitor)
    captured = []
    async def save(alias, name, lease):
        captured.append(lease)
        return {'target': None}
    manager._save = save
    asyncio.run(manager.save('jetson'))
    assert captured == [None]


@pytest.mark.parametrize('targets', [('rpi', 'lab'), ('lab', 'rpi')])
def test_connect_retains_both_verified_targets_and_removes_only_requested(env, monkeypatch, targets):
    def inspect(alias, **kwargs):
        return {**identity(), 'alias': alias, 'hostname': f'{alias}.example.test',
                'known_fingerprints': [f'SHA256:{alias}']}

    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias', inspect)
    monitor = FakeMonitor()

    async def run():
        manager = SshConnections(monitor)
        first, second = [await manager.connect(alias, display_name=alias.upper()) for alias in targets]
        ids = [result['target']['host_id'] for result in (first, second)]
        assert set(monitor.settings.host_ids) == set(ids)
        assert {row['host_id']: row['display_name'] for row in manager.target()['targets']} == dict(
            zip(ids, (alias.upper() for alias in targets)))
        duplicate = await manager.connect(targets[0], display_name=targets[0].upper())
        assert duplicate['target']['host_id'] == ids[0]
        assert len(duplicate['targets']) == 2
        await manager.remove(expected_host_id=ids[0])
        assert monitor.settings.host_ids == (ids[1],)
        assert [row['host_id'] for row in manager.target()['targets']] == [ids[1]]

    asyncio.run(run())


def test_reconnect_updates_only_one_credential_generation_and_fingerprint(env, tmp_path, monkeypatch):
    from dataclasses import replace
    from odessy.ssh.identity import SshHost, SshIdentity

    fingerprints = {'camera': 'SHA256:camera-key', 'lab': 'SHA256:lab-key'}

    def host(alias, **kwargs):
        return SshHost(alias, alias + '.example.test', 'tester', kwargs.get('port') or 22)

    def trust(host, **kwargs):
        return SshIdentity(host, (('ssh-ed25519', fingerprints[host.alias]),),
                           public_keys=(('ssh-ed25519', 'fixture'),))

    def inspect(alias, **kwargs):
        resolved = host(alias, **kwargs)
        return {**identity(), 'alias': alias, 'hostname': resolved.hostname, 'port': resolved.port,
                'known_fingerprints': [fingerprints[alias]]}

    monkeypatch.setattr('odessy.application.ssh_connections.inspect_alias', inspect)
    monkeypatch.setattr('odessy.application.ssh_connections.resolve_host', host)
    monkeypatch.setattr('odessy.ssh.identity.read_identity', trust)
    monitor = FakeMonitor()
    helper = tmp_path / 'helper.exe'
    helper.write_bytes(b'fixture')
    monitor.settings = replace(monitor.settings, binary=str(helper), state_dir=str(tmp_path / 'state'))

    async def run():
        manager = SshConnections(monitor)
        try:
            camera = (await manager.connect('camera', display_name='Shelf', password='never-persist-this'))['target']
            lab = (await manager.connect('lab', display_name='Lab'))['target']
            await manager.enable_execution(camera['host_id'])
            await manager.enable_execution(lab['host_id'])
            _, lab_grant = manager.execution_status()['connections']
            old_lease = manager._targets()[camera['host_id']].lease
            assert old_lease.active
            fingerprints['camera'] = 'SHA256:rotated'
            refreshed = (await manager.connect('camera', password='different-secret'))['target']
            assert refreshed['host_id'] == camera['host_id']
            assert refreshed['display_name'] == 'Shelf'
            assert refreshed['fingerprint'] == fingerprints['camera']
            assert refreshed['generation'] != camera['generation']
            assert not old_lease.active
            assert manager.execution_status()['connections'] == [lab_grant]
            assert next(row for row in manager.target()['targets'] if row['host_id'] == lab['host_id']) == lab
            metadata = (tmp_path / 'state' / 'ssh-devices.json').read_text()
            assert not any(value in metadata for value in ('never-persist-this', 'different-secret', 'lease', 'token'))
        finally:
            manager.close()
        restarted = FakeMonitor()
        restarted.settings = replace(restarted.settings, state_dir=str(tmp_path / 'state'))
        restored = SshConnections(restarted)
        await restored.restore()
        result = {row['host_id']: row for row in restored.target()['targets']}
        assert result[lab['host_id']]['connected']
        assert not result[camera['host_id']]['connected'] and result[camera['host_id']]['password_required']
        with pytest.raises(SshConnectionError, match='disconnected'):
            await restored.enable_execution(camera['host_id'])
        assert not restored.execution_status()['connections']

    asyncio.run(run())
