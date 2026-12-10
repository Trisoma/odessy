"""Application-level actions for verified SSH devices and legacy SSH settings.

Polling, freshness, events and host projection belong to the Go monitoring service
(prompt 18). This module only lists/reviews aliases, runs one bounded connection
test, optionally persists legacy selections, and asks the existing
supervisor to reconfigure. It never edits known_hosts or private key files.
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from odessy.config.config_file import (
    _atomic_text,
    read_env_text,
    restore_env_text,
    update_env_values,
    user_config_file,
    validate_env_value,
)
from odessy.ssh.identity import (
    SshError,
    inspect_alias,
    list_aliases,
    probe_connection,
    resolve_host,
    _validate_alias,
)
from odessy.ssh.password import PasswordLease
from odessy.monitoring.settings import SshMonitorTarget

_REMEMBERED_FIELDS = ('host_id', 'alias', 'display_name', 'hostname', 'user', 'port', 'fingerprint', 'authentication')


class SshConnectionError(ValueError):
    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


class SshConnections:
    def __init__(self, monitor, hardware=None):
        self.monitor = monitor
        self.hardware = hardware
        self._lock = asyncio.Lock()
        self._login_verified = False
        self._verified_identity = None
        self._execution_epoch = 0

    async def enable_execution(self, host_id=None):
        async with self._lock:
            return await self._enable_execution(host_id)

    async def _enable_execution(self, host_id=None):
        epoch = self._execution_epoch
        from odessy.tools.ssh_executor import connections, add
        from odessy.tools.lan_executor import current as lan_target
        if lan_target() is not None:raise SshConnectionError('Disconnect experimental LAN execution first.',status=409)
        connection = await self._verified_connection(host_id)
        if any(c.target == connection.target for c in connections()):
            raise SshConnectionError('This device already has command access.', status=409)
        if epoch != self._execution_epoch:
            raise SshConnectionError('SSH selection was cancelled. Reconnect and review again.',status=409)
        if lan_target() is not None:
            raise SshConnectionError('LAN execution changed while selecting SSH. Disconnect it first.',status=409)
        add(connection)
        return self.execution_status()

    async def _verified_connection(self, host_id=None):
        from odessy.tools.ssh_executor import SshExecutionConnection
        settings = self._settings()
        if host_id is None:
            host_id = self._selected_id(settings)
        target = self._targets().get(host_id)
        if target is not None:
            if not self._public(target)['connected']:
                raise SshConnectionError('This device is disconnected. Reconnect it in Devices.', status=409)
            from odessy.ssh.identity import read_identity
            try:
                host = await asyncio.to_thread(resolve_host, target.alias, ssh=self._binary(settings),
                                               config_path=self._config(settings), port=target.port)
                identity = await asyncio.to_thread(read_identity, host, ssh=self._binary(settings))
            except (SshError, OSError) as error:
                raise SshConnectionError(str(error), status=409) from None
            if ((host.hostname.lower(), host.user, host.port) != self._endpoint(target)
                    or target.fingerprint not in {fp for _, fp in identity.fingerprints}):
                raise SshConnectionError('SSH identity changed. Reconnect before enabling access.', status=409)
            if host.proxy_jump or not identity.public_keys:
                raise SshConnectionError('Access requires a direct SSH connection and a trusted public key.', status=409)
            return SshExecutionConnection(host, target.display_name, target.fingerprint,
                                          self._binary(settings), target.lease, settings.binary,
                                          public_keys=identity.public_keys, host_id=host_id)
        if host_id != settings.ssh_host_id:
            raise SshConnectionError('Unknown SSH device. Refresh Devices and try again.', status=409)
        if not self._login_verified or not settings.ssh_alias:
            raise SshConnectionError('Connect and verify SSH login first.',status=409)
        from odessy.ssh.identity import read_identity
        try:
            host=await asyncio.to_thread(resolve_host,settings.ssh_alias,ssh=self._binary(settings),
                config_path=self._config(settings),port=settings.ssh_port or None)
            identity=await asyncio.to_thread(read_identity,host,ssh=self._binary(settings))
        except (SshError, OSError) as error:
            raise SshConnectionError(str(error),status=409) from None
        if not identity.known:raise SshConnectionError('SSH host identity is no longer trusted.',status=409)
        verified = self._verified_identity or {}
        if ((host.hostname, host.user, host.port) !=
                (verified.get('hostname'), verified.get('user'), verified.get('port'))
                or identity.primary_fingerprint not in verified.get('known_fingerprints', ())):
            raise SshConnectionError('SSH identity changed since login. Reconnect before selecting execution.',status=409)
        if host.proxy_jump:
            raise SshConnectionError('SSH execution preview supports direct connections; jump hosts are unavailable.',status=409)
        if not identity.public_keys:
            raise SshConnectionError('Trusted SSH public key unavailable. Reconnect.',status=409)
        lease=getattr(self.monitor,'ssh_password_lease',None)
        if settings.ssh_authentication=='password' and not getattr(lease,'active',False):
            raise SshConnectionError('SSH password expired. Reconnect.',status=409)
        helper=getattr(settings,'binary','')
        return SshExecutionConnection(host, settings.ssh_display_name or host.alias,
            identity.primary_fingerprint, self._binary(settings), lease, helper,
            public_keys=identity.public_keys, host_id=host_id)

    async def enable_hardware(self, host_id):
        async with self._lock:
            settings = self._settings()
            if not host_id:
                raise SshConnectionError('Select the verified SSH device in Devices.', status=409)
            epoch = self._execution_epoch
            previous = self._targets().get(host_id)
            legacy_identity = self._verified_identity

            def revalidate():
                if (epoch != self._execution_epoch or
                        (previous is not None and self._targets().get(host_id) is not previous) or
                        (previous is None and (self._settings().ssh_host_id != host_id or
                         self._verified_identity is not legacy_identity or not self._login_verified))):
                    raise PermissionError('Connection changed during hardware enablement.')

            connection = await self._verified_connection(host_id)
            try:
                await self.hardware.enable(connection, host_id, revalidate=revalidate)
            except (OSError, ValueError, TimeoutError) as error:
                raise SshConnectionError('Could not verify controller capabilities. Check the staged controller and reconnect.', status=409) from error
            return self.hardware_status()

    def hardware_status(self):
        return {'devices': self.hardware.inventory()}

    def disable_hardware(self, device_id):
        self._execution_epoch += 1
        lease = self.hardware.disable(device_id)
        if lease is not None and lease is not getattr(self.monitor, 'ssh_password_lease', None) and not self._owns_lease(lease):
            lease.close()
        return self.hardware_status()

    def _owns_lease(self, lease):
        from odessy.tools.ssh_executor import owns_lease
        return (any(target.lease is lease for target in self._targets().values())
                or owns_lease(lease) or (self.hardware is not None and self.hardware.owns_lease(lease)))

    def execution_status(self):
        from odessy.tools.ssh_executor import current, connections
        connection=current()
        return {'execution':connection.public() if connection else None,
                'connections': [c.public() for c in connections()], 'multi_host': True}

    def disable_execution(self, connection_id=None):
        from odessy.tools.ssh_executor import connections
        self._execution_epoch += 1
        targets = [connection for connection in connections()
                   if connection_id is None or connection.connection_id == connection_id]
        if connection_id is not None and not targets:
            raise SshConnectionError('SSH connection no longer exists. Refresh the device list.', status=409)
        for connection in targets:
            self._disconnect_execution(connection)
        return self.execution_status()

    def _disconnect_execution(self, connection):
        from odessy.tools.ssh_executor import disconnect
        shared = (any(target.lease is connection.lease for target in self._targets().values())
                  or self.hardware is not None and self.hardware.owns_lease(connection.lease))
        disconnect(connection.connection_id, keep_lease=shared)

    def _settings(self):
        settings = getattr(self.monitor, 'settings', None)
        if settings is None:
            raise SshConnectionError('Monitoring is unavailable on this service.', status=503)
        return settings

    def _binary(self, settings):
        return settings.ssh_binary or shutil.which('ssh')

    def _config(self, settings):
        return settings.ssh_config or None

    def _config_file(self):
        explicit = os.environ.get('ODESSY_CONFIG_FILE', '').strip()
        return Path(explicit) if explicit else user_config_file()

    @staticmethod
    def host_id(alias: str) -> str:
        return 'host_' + hashlib.sha256(alias.encode('utf-8')).hexdigest()

    def _targets(self):
        return {row.host_id: row for row in getattr(getattr(self.monitor, 'settings', None), 'ssh_targets', ())}

    @staticmethod
    def _selected_id(settings):
        return getattr(settings, 'ssh_selected_id', '') or settings.ssh_host_id

    @staticmethod
    def _endpoint(target):
        return target.hostname, target.user, target.port

    def _public(self, target):
        connected = (target.connected and
                     target.host_id not in getattr(self.monitor, 'ssh_failed_targets', ()))
        return {'host_id': target.host_id, 'alias': target.alias, 'display_name': target.display_name,
                'port': target.port, 'fingerprint': target.fingerprint, 'generation': target.generation,
                'connected': connected, 'monitoring': True, 'authentication': target.authentication,
                'temporary': True, 'password_required': target.authentication == 'password' and not target.connected}

    def target(self) -> dict[str, object]:
        settings = self._settings()
        rows = {key: self._public(row) for key, row in self._targets().items()}
        if settings.ssh_alias and settings.ssh_host_id not in rows:
            rows[settings.ssh_host_id] = {
                'alias': settings.ssh_alias,
                'host_id': settings.ssh_host_id,
                'display_name': settings.ssh_display_name or settings.ssh_alias,
                'monitoring': bool(settings.ssh_monitoring),
                'config': settings.ssh_config,
                'authentication': settings.ssh_authentication,
                'port': settings.ssh_port or None,
                'temporary': settings.ssh_temporary,
                'password_required': settings.ssh_authentication == 'password' and not bool(
                    getattr(getattr(self.monitor, 'ssh_password_lease', None), 'active', False)),
            }
        return {'schema_version': 1, 'target': rows.get(self._selected_id(settings)),
                'targets': list(rows.values())}

    async def aliases(self) -> dict[str, object]:
        settings = self._settings()
        try:
            values = await asyncio.to_thread(list_aliases, self._config(settings))
        except Exception as error:  # noqa: BLE001 - report, never dump config
            raise SshConnectionError(f'SSH configuration could not be read: {error}') from None
        saved = settings.ssh_alias
        if saved and saved not in values:
            values = (*values, saved)
        return {'schema_version': 1,
                'aliases': [{'alias': alias, 'saved': alias == saved} for alias in values]}

    async def inspect(self, alias: str, *, port: int | None = None) -> dict[str, object]:
        settings = self._settings()
        binary = self._binary(settings)
        if not binary:
            raise SshConnectionError('OpenSSH client is not installed.', status=503)
        try:
            result = await asyncio.to_thread(
                inspect_alias, alias, ssh=binary,
                ssh_keygen=shutil.which('ssh-keygen') or 'ssh-keygen',
                ssh_keyscan=shutil.which('ssh-keyscan') or 'ssh-keyscan',
                config_path=self._config(settings), **({'port': port} if port is not None else {}))
        except SshError as error:
            raise SshConnectionError(str(error), status=409 if error.code == 'SSH_HOST_KEY_UNKNOWN' else 400) from None
        return {'schema_version': 1, 'identity': result}

    async def test(self, alias: str, password: str = '', *, lease=None, port: int | None = None,
                   reuse_saved_credentials: bool = True) -> dict[str, object]:
        settings = self._settings()
        # Snapshot the owner and credential together before either awaited lookup.
        saved_lease = getattr(self.monitor, 'ssh_password_lease', None)
        reviewed = await self.inspect(alias, **({'port': port} if port is not None else {}))
        identity = reviewed['identity']
        if not identity['known']:
            raise SshConnectionError(
                'Host key is not in known_hosts. Verify the fingerprint independently, '
                'add it to your OpenSSH known_hosts, then test again.', status=409)
        if identity['changed']:
            raise SshConnectionError(
                'Host key changed. Odessy will not replace the trusted key. Compare the '
                'fingerprints and update your OpenSSH files deliberately.', status=409)
        host = await asyncio.to_thread(resolve_host, alias, ssh=self._binary(settings),
                                       config_path=self._config(settings), **({'port': port} if port is not None else {}))
        temporary = PasswordLease(password) if password else None
        try:
            credential = temporary or lease or (saved_lease
                if reuse_saved_credentials and settings.ssh_alias == alias and settings.ssh_port == (port or 0) else None)
            options = {}
            if credential is not None:
                helper = Path(settings.binary)
                if not helper.is_absolute() or not helper.is_file():
                    raise SshConnectionError('Password login needs the packaged monitoring helper.', status=503)
                options = dict(password_lease=credential, askpass=str(helper))
            result = await asyncio.to_thread(probe_connection, host,
                                             ssh=self._binary(settings), timeout=8, **options)
        except SshError as error:
            raise SshConnectionError(str(error), status=409) from None
        except ValueError:
            raise SshConnectionError('SSH password expired or is unavailable; enter it again.', status=409) from None
        finally:
            if temporary:
                temporary.close()
        return {'schema_version': 1, 'test': result, 'identity': identity}

    async def save(self, alias: str, display_name: str = '', password: str = '') -> dict[str, object]:
        async with self._lock:
            self._revoke_target(alias)
            self._login_verified=False
            old = getattr(self.monitor, 'ssh_password_lease', None)
            settings = self._settings()
            candidate = PasswordLease(password) if password else (
                old if settings.ssh_alias == alias and settings.ssh_port == 0 else None)
            try:
                result = await self._coordinated(self._save(alias, display_name, candidate))
            except BaseException:
                # A cancelled waiter may still have completed the coordinated save.
                current = getattr(self.monitor, 'ssh_password_lease', None)
                if candidate is not old and current is not candidate and candidate:
                    candidate.close()
                if current is candidate and old is not candidate and old and not self._owns_lease(old):
                    old.close()
                raise
            if old is not candidate and old and not self._owns_lease(old):
                old.close()
            return result

    async def connect(self, target: str, *, port: int | None = None, password: str = '', display_name: str = '') -> dict[str, object]:
        """Verify this endpoint; remember only its non-secret connection metadata."""
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise SshConnectionError('Port must be between 1 and 65535')
        if display_name:
            from odessy.devices.hardware import display_alias
            try:
                display_name = display_alias(display_name)
            except ValueError as error:
                raise SshConnectionError(str(error)) from None
        async with self._lock:
            candidate = PasswordLease(password) if password else None
            try:
                return await self._coordinated(self._connect(target, port, display_name, candidate))
            finally:
                if candidate is not None and not self._owns_lease(candidate):
                    candidate.close()

    async def _connect(self, alias, port, name, lease):
        settings = self._settings()
        try:
            _validate_alias(alias)
        except SshError as error:
            raise SshConnectionError(str(error)) from None
        result = await self.test(alias, port=port, lease=lease, reuse_saved_credentials=False)
        if not result['test'].get('ok'):
            return {'schema_version': 1, 'connected': False, **result}
        identity = result['identity']
        fingerprints = identity['known_fingerprints']
        fingerprint = fingerprints[0]
        endpoint = identity['hostname'].lower(), identity['user'], port or identity['port']
        targets = self._targets()
        old = next((row for row in targets.values() if self._endpoint(row) == endpoint), None)
        host_id = old.host_id if old else self.host_id(json.dumps(endpoint, separators=(',', ':')))
        if not name:
            if old:
                name = old.display_name
            else:
                label = result['test'].get('hostname', '')
                valid_label = isinstance(label, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', label)
                name = label if '@' in alias and valid_label else alias[:120]
        row = SshMonitorTarget(host_id, alias, name, *endpoint, fingerprint, 'ssh:' + uuid4().hex,
                               'password' if lease else 'agent', lease)
        targets[host_id] = row
        updated = self._project(settings, targets, row)
        await self._apply_target_change(settings, updated, targets, verify_host_id=host_id)
        if old is not None:
            self._revoke_managed(old)
        return {'schema_version': 1, 'connected': True, **result, **self.target()}

    def _project(self, settings, targets, selected):
        previous = self._targets()
        host_ids = tuple(dict.fromkeys((*(h for h in settings.host_ids if h not in previous), *targets)))
        if len(host_ids) > 32:
            raise SshConnectionError('Disconnect a device before adding more than 32 monitored hosts.', status=409)
        selected_id = selected.host_id if selected else ''
        if settings.ssh_alias and not settings.ssh_temporary:
            return replace(settings, enabled=settings.enabled or bool(targets), host_ids=host_ids,
                           ssh_targets=tuple(targets.values()), ssh_selected_id=selected_id)
        enabled = bool(host_ids or settings.include_local or (settings.link_binary and Path(settings.link_binary).is_file()))
        return replace(settings, enabled=enabled, host_ids=host_ids, ssh_targets=tuple(targets.values()),
                       ssh_selected_id=selected_id,
                       ssh_alias=selected.alias if selected else '', ssh_host_id=selected.host_id if selected else '',
                       ssh_display_name=selected.display_name if selected else '', ssh_monitoring=bool(selected),
                       ssh_authentication=selected.authentication if selected else 'agent',
                       ssh_port=selected.port if selected else 0, ssh_temporary=bool(selected))

    async def _apply_target_change(self, previous, updated, targets, *, verify_host_id=None):
        old_lease = getattr(self.monitor, 'ssh_password_lease', None)
        selected = targets.get(updated.ssh_host_id)
        if updated.ssh_temporary or not updated.ssh_alias:
            self.monitor.ssh_password_lease = selected.lease if selected else None
        try:
            await self.monitor.reconfigure(updated)
            failures = getattr(self.monitor, 'ssh_failed_targets', None)
            if verify_host_id and (verify_host_id in failures if failures is not None
                                   else getattr(self.monitor, 'ssh_error', '')):
                raise RuntimeError('The verified SSH identity is unavailable to monitoring.')
            await asyncio.to_thread(self._remember, targets)
        except Exception as error:
            self.monitor.ssh_password_lease = old_lease
            restored = await self._rollback(None, None, previous)
            suffix = ('The previous target was restored.' if restored else
                      'Odessy could not restore monitoring; restart it and verify Devices.')
            raise SshConnectionError(f'Could not update Devices: {error}. {suffix}', status=503) from None
        if (old_lease is not None and old_lease is not self.monitor.ssh_password_lease
                and not self._owns_lease(old_lease)):
            old_lease.close()

    def _remember_path(self):
        directory = getattr(self._settings(), 'state_dir', '')
        return Path(directory) / 'ssh-devices.json' if directory else None

    def _remember(self, targets):
        path = self._remember_path()
        if path is None:
            return
        if path.is_symlink():
            raise ValueError('The SSH device registry must not be a symbolic link.')
        rows = [{field: getattr(row, field) for field in _REMEMBERED_FIELDS} for row in targets.values()]
        _atomic_text(path, json.dumps({'version': 1, 'targets': rows}, ensure_ascii=False) + '\n')

    async def restore(self):
        """Retain cards on restart without restoring passwords or execution grants."""
        path = self._remember_path()
        if path is None or path.is_symlink():
            return
        try:
            with path.open(encoding='utf-8') as stream:
                data = json.loads(stream.read(65536))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('targets'), list):
            return
        records = {}
        for item in data['targets'][:32]:
            if not isinstance(item, dict) or set(item) != set(_REMEMBERED_FIELDS):
                continue
            if any(not isinstance(item[key], str) for key in _REMEMBERED_FIELDS if key != 'port'):
                continue
            try:
                row = SshMonitorTarget(**item, generation='ssh:' + uuid4().hex, verified=False)
                _validate_alias(row.alias)
                if (row.host_id != self.host_id(json.dumps(self._endpoint(row), separators=(',', ':')))
                        or row.authentication not in {'agent', 'password'} or type(row.port) is not int
                        or not 1 <= row.port <= 65535 or not isinstance(row.fingerprint, str)
                        or not row.fingerprint.startswith('SHA256:') or not isinstance(row.display_name, str)
                        or not 0 < len(row.display_name) <= 320):
                    continue
            except (SshError, TypeError, ValueError):
                continue
            records[row.host_id] = row
        if not records:
            return
        settings = self._settings()
        records = dict(list(records.items())[:max(0, 32 - len(settings.host_ids))])

        async def resume(row):
            if row.authentication == 'password':
                return row
            try:
                from odessy.ssh.identity import read_identity
                host = await asyncio.to_thread(resolve_host, row.alias, ssh=self._binary(settings),
                                               config_path=self._config(settings), port=row.port)
                trust = await asyncio.to_thread(read_identity, host, ssh=self._binary(settings))
                if ((host.hostname.lower(), host.user, host.port) == self._endpoint(row)
                        and row.fingerprint in {fp for _, fp in trust.fingerprints}):
                    result = await asyncio.to_thread(probe_connection, host, ssh=self._binary(settings), timeout=8)
                    return replace(row, verified=bool(result.get('ok')))
            except (OSError, SshError):
                pass
            return row

        rows = await asyncio.gather(*(resume(row) for row in records.values()))
        targets = {row.host_id: row for row in rows}
        selected = rows[-1] if rows and not settings.ssh_alias else None
        self.monitor.settings = self._project(settings, targets, selected)

    def _revoke_managed(self, row):
        from odessy.tools.ssh_executor import connections
        if self.hardware is not None:
            for device_id in self.hardware.matching_ids(host_id=row.host_id):
                self.disable_hardware(device_id)
        for connection in connections():
            if connection.host_id == row.host_id:
                self._disconnect_execution(connection)
        if row.lease is not None and not self._owns_lease(row.lease):
            row.lease.close()

    async def rename(self, host_id, name):
        from odessy.devices.hardware import display_alias
        try:
            name = display_alias(name)
        except ValueError as error:
            raise SshConnectionError(str(error)) from None
        async with self._lock:
            settings = self._settings()
            targets = self._targets()
            row = targets.get(host_id)
            if row is None:
                raise SshConnectionError('Unknown SSH device. Refresh Devices and try again.', status=409)
            targets[host_id] = replace(row, display_name=name)
            await self._coordinated(self._rename(settings, targets, host_id, name))
            return self.target()

    async def _rename(self, settings, targets, host_id, name):
        updated = self._project(settings, targets, targets.get(self._selected_id(settings)))
        try:
            await asyncio.to_thread(self._remember, targets)
        except (OSError, ValueError) as error:
            raise SshConnectionError(f'Could not save the device name: {error}', status=503) from None
        # The public inventory takes names from the registry. Do not restart other pollers for a label.
        self.monitor.settings = updated
        if self.hardware is not None:
            self.hardware.rename_host(host_id, name)
        from odessy.tools.ssh_executor import connections
        for connection in connections():
            if connection.host_id == host_id:
                connection.name = name

    async def _coordinated(self, operation):
        # Keep the lock until file writes and runtime transition have settled.
        task = asyncio.create_task(operation)
        cancelled = False
        while True:
            try:
                result = await asyncio.shield(task)
                break
            except asyncio.CancelledError:
                if task.cancelled():
                    raise
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError
        return result

    async def _save(self, alias: str, display_name: str, lease=None) -> dict[str, object]:
        settings = self._settings()
        if self.monitor is None:
            raise SshConnectionError('Monitoring service is unavailable.', status=503)
        try:
            _validate_alias(alias)
        except SshError as error:
            raise SshConnectionError(str(error), status=400) from None
        display_name = display_name.strip() or alias
        try:
            validate_env_value(display_name)
        except ValueError as error:
            raise SshConnectionError(f'Invalid display name: {error}', status=400) from None
        result = await self.test(alias, lease=lease) if lease is not None else await self.test(alias)
        if not result['test'].get('ok'):
            raise SshConnectionError(str(result['test'].get('message') or 'SSH login failed'), status=409)
        host_id = self.host_id(alias)
        hosts = tuple(value for value in settings.host_ids
                      if value != host_id and (settings.ssh_temporary or value != settings.ssh_host_id))
        if host_id not in hosts:
            hosts = (*hosts, host_id)
        ssh_settings = replace(
            settings, enabled=True, host_ids=hosts,
            ssh_alias=alias, ssh_host_id=host_id,
            ssh_display_name=display_name,
            ssh_monitoring=True, ssh_authentication='password' if lease else 'agent',
            ssh_port=0, ssh_temporary=False, ssh_selected_id='',
        )
        values = {
            'ODESSY_SSH_COMPUTER': 'on',
            'ODESSY_SSH_MONITORING': 'on',
            'ODESSY_SSH_ALIAS': alias,
            'ODESSY_SSH_HOST_ID': host_id,
            'ODESSY_SSH_DISPLAY_NAME': display_name,
            'ODESSY_SSH_AUTHENTICATION': 'password' if lease else 'agent',
        }
        remove = ['ODESSY_SSH_CONFIG']
        if settings.ssh_config:
            values['ODESSY_SSH_CONFIG'] = settings.ssh_config
            remove = []
        path = self._config_file()
        try:
            previous = await asyncio.to_thread(read_env_text, path)
        except (OSError, ValueError) as error:
            raise SshConnectionError(f'Target could not be read: {error}', status=503) from None
        try:
            await asyncio.to_thread(update_env_values, path, values, remove=remove)
        except (OSError, ValueError) as error:
            raise SshConnectionError(f'Target could not be saved: {error}', status=503) from None
        old_lease = getattr(self.monitor, 'ssh_password_lease', None)
        self.monitor.ssh_password_lease = lease
        try:
            await self.monitor.reconfigure(ssh_settings)
            if getattr(self.monitor, 'ssh_error', ''):
                raise RuntimeError(self.monitor.ssh_error)
        except Exception as error:
            self.monitor.ssh_password_lease = old_lease
            restored = await self._rollback(path, previous, settings)
            suffix = ('The previous target was restored.' if restored else
                      'The previous target could not be fully restored; restart Odessy and verify it.')
            raise SshConnectionError(
                f'Monitoring did not start: {error}. {suffix}', status=503) from None
        self._verified_identity = dict(result['identity'])
        self._login_verified=True
        return {'schema_version': 1, 'connected': True, 'target': self.target()['target'],
                'identity': result['identity'], 'test': result['test']}

    async def remove(self, expected_host_id: str | None = None) -> dict[str, object]:
        async with self._lock:
            settings = self._settings()
            host_id = expected_host_id or self._selected_id(settings)
            targets = self._targets()
            row = targets.pop(host_id, None)
            if row is not None:
                selected = targets.get(self._selected_id(settings)) or next(reversed(targets.values()), None)
                updated = self._project(settings, targets, selected)
                await self._coordinated(self._remove_managed(settings, updated, targets, row))
                return {'schema_version': 1, 'removed': True, 'message': 'Device disconnected. Your SSH keys did not change.', **self.target()}
            if expected_host_id is not None and settings.ssh_host_id != expected_host_id:
                raise SshConnectionError('The SSH device changed. Refresh Devices and try again.', status=409)
            return await self._coordinated(self._remove())

    async def _remove_managed(self, settings, updated, targets, row):
        await self._apply_target_change(settings, updated, targets)
        self._revoke_managed(row)

    async def _remove(self) -> dict[str, object]:
        settings = self._settings()
        old = settings.ssh_host_id
        hosts = tuple(value for value in settings.host_ids if value != old)
        enabled = bool(hosts) or settings.include_local or bool(settings.link_binary and Path(settings.link_binary).is_file())
        ssh_settings = replace(
            settings, enabled=enabled, host_ids=hosts,
            ssh_alias='', ssh_host_id='', ssh_display_name='',
            ssh_config='', ssh_monitoring=False, ssh_authentication='agent',
            ssh_port=0, ssh_temporary=False,
            ssh_selected_id=next(reversed(self._targets()), ''),
        )
        if settings.ssh_temporary:
            try:
                await self.monitor.reconfigure(ssh_settings)
            except Exception:
                await self.monitor.reconfigure(settings)
                raise SshConnectionError('Disconnect failed; the previous connection was restored.', status=503) from None
            self._revoke_target(settings.ssh_alias, port=settings.ssh_port or None)
            self._forget_login()
            return {'schema_version': 1, 'removed': True,
                    'message': 'Disconnected. The temporary password was forgotten. OS SSH access is unchanged.'}
        path = self._config_file()
        try:
            previous = await asyncio.to_thread(read_env_text, path)
        except (OSError, ValueError) as error:
            raise SshConnectionError(f'Target could not be read: {error}', status=503) from None
        try:
            await asyncio.to_thread(
                update_env_values, path, {},
                remove=['ODESSY_SSH_COMPUTER', 'ODESSY_SSH_MONITORING',
                        'ODESSY_SSH_ALIAS', 'ODESSY_SSH_HOST_ID',
                        'ODESSY_SSH_DISPLAY_NAME', 'ODESSY_SSH_CONFIG', 'ODESSY_SSH_AUTHENTICATION'])
        except (OSError, ValueError) as error:
            raise SshConnectionError(f'Target could not be removed: {error}', status=503) from None
        if self.monitor is not None:
            try:
                await self.monitor.reconfigure(ssh_settings)
            except Exception as error:
                restored = await self._rollback(path, previous, settings)
                suffix = ('The previous target was restored.' if restored else
                          'The previous target could not be fully restored; restart Odessy and verify it.')
                raise SshConnectionError(
                    f'Monitoring did not stop: {error}. {suffix}', status=503) from None
        self._revoke_target(settings.ssh_alias, port=settings.ssh_port or None)
        self._forget_login()
        return {'schema_version': 1,
                'removed': True,
                'message': 'Removed from Odessy. This did not revoke your SSH key or '
                           'authorized_keys access on the host; remove those separately if needed.'}

    def _revoke_target(self, alias, *, port=None):
        from odessy.tools.ssh_executor import connections
        if self.hardware is not None:
            for device_id in self.hardware.matching_ids(alias=alias, port=port):
                self.disable_hardware(device_id)
        for connection in connections():
            if connection.host.alias == alias and (port is None or connection.host.port == port):
                self._disconnect_execution(connection)

    def close(self):
        if self.hardware is not None:
            for device_id in self.hardware.matching_ids():
                self.disable_hardware(device_id)
        self.disable_execution()
        for row in self._targets().values():
            if row.lease is not None and row.lease is not getattr(self.monitor, 'ssh_password_lease', None):
                row.lease.close()
        self._forget_login()

    def _forget_login(self):
        self._login_verified=False
        self._verified_identity=None
        lease = getattr(self.monitor, 'ssh_password_lease', None)
        if lease:
            self.monitor.ssh_password_lease = None
            lease.close()

    async def _rollback(self, path, previous, settings) -> bool:
        """Best-effort restore after a runtime change failed; never claim saved."""

        file_ok = True
        runtime_ok = True
        if path is not None:
            try:
                await asyncio.to_thread(restore_env_text, path, previous)
            except Exception:
                file_ok = False
        try:
            await self.monitor.reconfigure(settings)
        except Exception:
            runtime_ok = False
        return file_ok and runtime_ok


def register(app, monitor, hardware=None):
    from fastapi import HTTPException, Request

    manager = SshConnections(monitor, hardware)
    app.state.ssh_connections = manager

    async def body(request: Request) -> dict:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 8192:
                raise HTTPException(400, 'Request is too large')
        import json
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, 'Invalid JSON') from None
        if not isinstance(value, dict):
            raise HTTPException(400, 'Invalid request')
        return value

    def failure(error: SshConnectionError):
        raise HTTPException(error.status, str(error))

    @app.get('/v1/ssh/execution')
    async def ssh_execution_status():return manager.execution_status()

    def idle():
        if any(c.running or c.pending_approvals for c in app.state.sessions.values()):
            raise HTTPException(409,'Stop active turns before changing the SSH execution target')

    def publish_devices():
        if hardware is not None:
            for controller in tuple(app.state.sessions.values()):
                if getattr(controller, 'engine', None) == 'legacy':
                    controller.emit('devices_changed', {})

    if hardware is not None:
        @app.get('/v1/ssh/hardware')
        async def hardware_status():
            return manager.hardware_status()

        @app.post('/v1/ssh/hardware')
        async def enable_hardware(request: Request):
            data = await body(request)
            if (set(data) != {'host_id', 'confirmed'} or data.get('confirmed') is not True
                    or not isinstance(data.get('host_id'), str)):
                raise HTTPException(400, 'Confirm camera and mount control on this verified device.')
            try:
                result = await manager.enable_hardware(data['host_id'])
            except SshConnectionError as error:
                failure(error)
            publish_devices()
            return result

        @app.patch('/v1/ssh/hardware/{device_id}')
        async def rename_hardware(device_id: str, request: Request):
            data = await body(request)
            if set(data) != {'alias'}:
                raise HTTPException(400, 'Provide one display name.')
            try:
                host_id = hardware.entry(device_id).host_id
                if host_id in manager._targets():
                    await manager.rename(host_id, data['alias'])
                else:
                    hardware.rename(device_id, data['alias'])
            except SshConnectionError as error:
                failure(error)
            except ValueError as error:
                raise HTTPException(400, str(error)) from None
            except PermissionError as error:
                raise HTTPException(409, str(error)) from None
            publish_devices()
            return manager.hardware_status()

        @app.delete('/v1/ssh/hardware/{device_id}')
        async def disable_hardware(device_id: str):
            result = manager.disable_hardware(device_id)
            publish_devices()
            return result

    @app.post('/v1/ssh/execution')
    async def ssh_enable_execution(request: Request):
        data=await body(request)
        if (set(data) - {'confirmed', 'host_id'} or data.get('confirmed') is not True
                or ('host_id' in data and (not isinstance(data['host_id'], str) or not data['host_id']))):
            raise HTTPException(400,'Confirm remote account execution without a sandbox')
        idle()
        try:
            previous = {c['connection_id'] for c in manager.execution_status()['connections']}
            result = await manager.enable_execution(data.get('host_id'))
            try:
                idle()
            except HTTPException:
                for connection in result['connections']:
                    if connection['connection_id'] not in previous:
                        manager.disable_execution(connection['connection_id'])
                raise
            return result
        except SshConnectionError as error:failure(error)

    @app.delete('/v1/ssh/execution')
    async def ssh_disable_execution(connection_id: str | None = None):
        try:
            return manager.disable_execution(connection_id)
        except SshConnectionError as error:failure(error)

    @app.get('/v1/ssh/aliases')
    async def ssh_aliases():
        try:
            return await manager.aliases()
        except SshConnectionError as error:
            failure(error)

    @app.get('/v1/ssh/target')
    async def ssh_target():
        try:
            return manager.target()
        except SshConnectionError as error:
            failure(error)

    @app.post('/v1/ssh/inspect')
    async def ssh_inspect(request: Request):
        data = await body(request)
        if set(data) != {'alias'} or not isinstance(data['alias'], str) or not data['alias']:
            raise HTTPException(400, 'Choose one SSH alias')
        try:
            return await manager.inspect(data['alias'])
        except SshConnectionError as error:
            failure(error)

    @app.post('/v1/ssh/test')
    async def ssh_test(request: Request):
        data = await body(request)
        if set(data) - {'alias', 'password'} or not isinstance(data.get('alias'), str) or not data['alias']:
            raise HTTPException(400, 'Enter an SSH target')
        password = data.get('password', '')
        if not isinstance(password, str) or len(password) > 1024 or any(c in password for c in '\r\n\x00'):
            raise HTTPException(400, 'Invalid password')
        try:
            return await manager.test(data['alias'], password)
        except SshConnectionError as error:
            failure(error)

    @app.post('/v1/ssh/connect')
    async def ssh_connect(request: Request):
        idle()
        data = await body(request)
        if set(data) - {'target', 'port', 'password', 'display_name'} or not isinstance(data.get('target'), str) or not data['target']:
            raise HTTPException(400, 'Enter user@hostname or an SSH alias')
        port = data.get('port')
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise HTTPException(400, 'Port must be between 1 and 65535')
        password = data.get('password', '')
        if not isinstance(password, str) or len(password) > 1024 or any(c in password for c in '\r\n\x00'):
            raise HTTPException(400, 'Invalid password')
        display_name = data.get('display_name', '')
        if not isinstance(display_name, str):
            raise HTTPException(400, 'Enter a valid display name.')
        try:
            return await manager.connect(data['target'], port=port, password=password, display_name=display_name)
        except SshConnectionError as error:
            failure(error)
        finally:
            publish_devices()

    @app.post('/v1/ssh/target')
    async def ssh_save(request: Request):
        data = await body(request)
        if set(data) - {'alias', 'display_name', 'password'} or not isinstance(data.get('alias'), str) or not data['alias']:
            raise HTTPException(400, 'Choose one SSH alias')
        display = data.get('display_name', '')
        if not isinstance(display, str) or len(display) > 200:
            raise HTTPException(400, 'Invalid display name')
        password = data.get('password', '')
        if not isinstance(password, str) or len(password) > 1024 or any(c in password for c in '\r\n\x00'):
            raise HTTPException(400, 'Invalid password')
        try:
            return await manager.save(data['alias'], display, password)
        except SshConnectionError as error:
            failure(error)

    @app.delete('/v1/ssh/target')
    async def ssh_remove():
        try:
            return await manager.remove()
        except SshConnectionError as error:
            failure(error)
        finally:
            publish_devices()

    @app.patch('/v1/ssh/target/{host_id}')
    async def ssh_rename_device(host_id: str, request: Request):
        idle()
        data = await body(request)
        if set(data) != {'display_name'}:
            raise HTTPException(400, 'Provide one display name.')
        try:
            result = await manager.rename(host_id, data['display_name'])
        except SshConnectionError as error:
            failure(error)
        publish_devices()
        return result

    @app.delete('/v1/ssh/target/{host_id}')
    async def ssh_remove_device(host_id: str):
        idle()
        try:
            result = await manager.remove(expected_host_id=host_id)
        except SshConnectionError as error:
            failure(error)
        publish_devices()
        return result
