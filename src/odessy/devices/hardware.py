"""Typed camera and mount access for verified Devices connections."""
from __future__ import annotations

import hashlib
import json
import time
import unicodedata
import uuid
from dataclasses import dataclass, replace
from types import SimpleNamespace

from odessy.application.artifacts import ArtifactStore
from odessy.tools.tool_contracts import DEVICE_SCHEMAS, tool_description

from .jobs import DeviceJobService
from .photos import ModelPhoto, expose_photo
from .raspfan import HybridTransport, RaspFanServer, Response, SERVO_OPERATIONS, SshControllerClient, WIRE_OPERATION
from .servo_plan import validate_motion_arguments


MOTION_UNAVAILABLE_REASON = (
    'Motion is not ready. Start the Pi PWM service and verify the mount reference for this Pi boot, '
    'then select Recheck capabilities in Devices.'
)


def display_alias(value):
    if not isinstance(value, str) or len(value) > 120 or any(unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('Enter a device name of up to 120 characters without control characters.')
    result = ' '.join(value.split())
    if not result:
        raise ValueError('Enter a device name.')
    return result


def _alias_key(value):
    return unicodedata.normalize('NFKC', value).casefold()


@dataclass(frozen=True)
class HardwareDevice:
    id: str
    alias: str
    generation: int
    capabilities: frozenset[str]
    simulated: bool = False


@dataclass(frozen=True)
class EnabledDevice:
    device: HardwareDevice
    connection: object
    host_id: str
    binding: str


class HardwareFleet:
    """Application-owned grants; never enrolls an SSH shell execution target."""

    timeout = 25

    def __init__(self, database, *, client_factory=SshControllerClient, simulated=False):
        self.simulated = simulated
        self.client_factory = client_factory
        self.transport = HybridTransport(None)
        self.service = DeviceJobService(ArtifactStore(database), self.transport)
        self._enabled: dict[str, EnabledDevice] = {}
        self._generation = 0

    def close(self):
        self.service.artifacts.close()

    def owns_lease(self, lease):
        return lease is not None and any(e.connection.lease is lease for e in self._enabled.values())

    @staticmethod
    def identity(connection):
        host = connection.host
        key = json.dumps([host.hostname.lower(), host.user, host.port, connection.fingerprint])
        return 'device-' + hashlib.sha256(key.encode()).hexdigest()

    def _client(self, connection, preflight):
        def check():
            if connection.revoked or (connection.lease is not None and not connection.lease.active):
                raise PermissionError('Device connection expired or was revoked. Reconnect in Devices.')
            preflight()
        return self.client_factory(connection, preflight=check)

    async def enable(self, connection, host_id, *, revalidate):
        alias = display_alias(connection.name)
        client = self._client(connection, revalidate)
        expected = client.binding()
        operation = 'controller.capabilities'
        operation_id = uuid.uuid4().hex
        try:
            await client.open(expected)
            client.send({'version': 1, 'operation_id': operation_id, 'operation': operation,
                         'deadline': time.time() + 8, 'arguments': {}})
            data = await client.receive(9)
            response = Response.parse(data, operation_id=operation_id, operation=operation)
            flags = response.result
            if (response.outcome != 'completed' or response.image_b64 is not None
                    or set(flags) != {'status', 'photo', 'motion'}
                    or any(type(value) is not bool for value in flags.values()) or not flags['status']):
                raise ValueError('The controller did not confirm its capabilities.')
        finally:
            await client.close()
        if client.binding() != expected:
            raise PermissionError('Device connection changed while checking capabilities.')
        device_id = self.identity(connection)
        for key, entry in tuple(self._enabled.items()):
            if key == device_id or entry.host_id == host_id:
                self.disable(key)
        self._generation += 1
        capabilities = {'device.status'}
        if flags['photo']:
            capabilities.add('device.image')
        if flags['motion']:
            capabilities.update(SERVO_OPERATIONS)
        device = HardwareDevice(device_id, alias, self._generation, frozenset(capabilities), self.simulated)
        self._enabled[device.id] = EnabledDevice(device, connection, host_id, expected)
        return self.public(self._enabled[device.id])

    def _preflight(self, entry):
        if self._enabled.get(entry.device.id) is not entry or entry.connection.revoked:
            raise PermissionError('Hardware authorization changed. Review the device again.')

    def client(self, entry):
        client = self._client(entry.connection, lambda: self._preflight(entry))
        if client.binding() != entry.binding:
            raise PermissionError('Device connection changed. Reconnect in Devices.')
        return client

    def disable(self, device_id):
        entry = self._enabled.pop(device_id, None)
        if entry is None:
            return None
        connection = entry.connection
        connection.revoked = True
        for process in tuple(connection.processes):
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
        self.service.disconnect(device_id, generation=entry.device.generation)
        return connection.lease

    def matching_ids(self, *, alias=None, port=None, host_id=None):
        return tuple(key for key, entry in self._enabled.items()
                     if (alias is None or entry.connection.host.alias == alias)
                     and (port is None or entry.connection.host.port == port)
                     and (host_id is None or entry.host_id == host_id))

    def rename(self, device_id, alias):
        entry = self.entry(device_id)
        clean = display_alias(alias)
        updated = replace(entry, device=replace(entry.device, alias=clean))
        self._enabled[device_id] = updated
        return self.public(updated)

    def rename_host(self, host_id, alias):
        for key in self.matching_ids(host_id=host_id):
            entry = self._enabled[key]
            self._enabled[key] = replace(entry, device=replace(entry.device, alias=alias))

    def entry(self, device_id):
        entry = self._enabled.get(device_id) if isinstance(device_id, str) else None
        if entry is None:
            raise PermissionError('Unknown or disabled device. Choose a device in Devices.')
        self.client(entry)
        return entry

    @staticmethod
    def public(entry):
        d = entry.device
        motion_ready = SERVO_OPERATIONS <= d.capabilities
        result = {'id': d.id, 'name': d.alias, 'alias': d.alias, 'host_id': entry.host_id,
                'kind': 'device', 'connected': True, 'simulated': d.simulated,
                'capabilities': sorted(d.capabilities), 'motion_ready': motion_ready}
        if not motion_ready:
            result['motion_unavailable_reason'] = MOTION_UNAVAILABLE_REASON
        return result

    def inventory(self):
        result = []
        for entry in self._enabled.values():
            try:
                self.client(entry)
            except PermissionError:
                continue
            result.append(self.public(entry))
        return result

    def server_factory(self, *args, **kwargs):
        return HardwareServer(*args, **kwargs)


def unconfirmed_device_result(operation, result):
    return (operation in WIRE_OPERATION and result.get('state') == 'unconfirmed'
            and result.get('dispatched') is True and bool(result.get('id')))


def unconfirmed_text(alias):
    return f'I could not confirm what happened on {alias}. I did not retry.'


_SPOKEN_OUTCOMES = {
    'en': {
        'unconfirmed': 'I could not confirm what happened on {alias}. I did not retry.',
        'failed': 'The requested action on {alias} did not complete.',
        'photo': '{alias} took a photo. You can see it in chat.',
        'movement': '{alias} completed the requested movement.',
        'status': '{alias} returned its status. You can see it in chat.',
    },
    'zh': {
        'unconfirmed': '我无法确认 {alias} 的操作结果，也没有重试。',
        'failed': '{alias} 未完成所请求的操作。',
        'photo': '{alias} 拍了一张照片。你可以在聊天中查看。',
        'movement': '{alias} 已完成所请求的动作。',
        'status': '{alias} 已返回状态。你可以在聊天中查看。',
    },
    'es': {
        'unconfirmed': 'No pude confirmar qué pasó en {alias}. No volví a intentarlo.',
        'failed': 'La acción solicitada en {alias} no se completó.',
        'photo': '{alias} tomó una foto. Puedes verla en el chat.',
        'movement': '{alias} completó el movimiento solicitado.',
        'status': '{alias} devolvió su estado. Puedes verlo en el chat.',
    },
}


def spoken_job_outcome(result, *, language='en'):
    # Keep authoritative outcomes even when no reviewed translation is available.
    translations = _SPOKEN_OUTCOMES.get(language, _SPOKEN_OUTCOMES['en'])
    messages = []
    for observation in getattr(result, 'tool_observations', ()):
        operation = observation.request.name
        job = observation.result
        if operation not in WIRE_OPERATION or 'generation' not in job or 'id' not in job:
            continue
        alias = job['alias']
        state = job['state']
        if state == 'unconfirmed':
            key = 'unconfirmed'
        elif state != 'completed':
            key = 'failed'
        elif operation == 'device.image':
            key = 'photo'
        elif operation in SERVO_OPERATIONS:
            key = 'movement'
        else:
            key = 'status'
        messages.append(translations[key].format(alias=alias))
    return ' '.join(messages) or None


class HardwareServer(RaspFanServer):
    """Resolve enabled hardware, then use the shared exact-approved job transport."""

    def __init__(self, *args, turn_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.turn_id = turn_id
        self._turn = None
        self._resolved = None
        self._lookup_blocked = False
        self._uncertain = False

    def _check_turn(self):
        turn = self.turn_id()
        if turn is None:
            raise PermissionError('Device actions require an active chat turn.')
        if turn != self._turn:
            self._turn = turn
            self._resolved = None
            self._lookup_blocked = False
            self._uncertain = False

    async def list_tools(self):
        return [SimpleNamespace(name=name, description=tool_description(name), inputSchema=DEVICE_SCHEMAS[name])
                for name in ('device.lookup', 'device.photo', *WIRE_OPERATION)]

    def execution_identity(self, arguments):
        entry = self._resolved_entry(arguments)
        d, c = entry.device, entry.connection
        return {'host': d.id, 'alias': d.alias, 'device_id': d.id, 'generation': d.generation,
                'session_id': self.session_id(), 'simulated': d.simulated, 'connection_id': c.connection_id,
                'fingerprint': c.fingerprint, 'address': c.host.hostname, 'user': c.host.user, 'port': c.host.port,
                'connection_binding': entry.binding, 'capabilities': sorted(d.capabilities), 'controller_version': 1}

    def _resolved_entry(self, arguments):
        self._check_turn()
        if self._uncertain:
            raise PermissionError('A device outcome is unconfirmed. Review it before starting a new request.')
        if self._lookup_blocked:
            raise PermissionError('Device name is unresolved. Ask the user to name a unique device in a new message.')
        entry = self.fleet.entry(arguments.get('device_id'))
        if self._resolved is not entry:
            raise PermissionError('Look up the exact device alias before requesting this action.')
        alias = _alias_key(entry.device.alias)
        if sum(_alias_key(row['alias']) == alias for row in self.fleet.inventory()) != 1:
            raise PermissionError('The device alias is no longer unique.')
        return entry

    def operation_identity(self, name, arguments):
        self._resolve_operation(name, arguments)
        return self.execution_identity(arguments)

    def _resolve_operation(self, name, arguments):
        entry = self._resolved_entry(arguments)
        if name not in entry.device.capabilities:
            if name in SERVO_OPERATIONS:
                raise PermissionError(MOTION_UNAVAILABLE_REASON)
            raise PermissionError('This device does not have that capability enabled.')
        return entry.device

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        if name == 'device.photo':
            self._check_turn()
            return self._read_photo(arguments)
        if name == 'device.lookup':
            self._check_turn()
            self._resolved = None
            if set(arguments) != {'alias'}:
                raise ValueError('Provide exactly one display alias.')
            key = _alias_key(display_alias(arguments['alias']))
            devices = self.fleet.inventory()
            matches = [item for item in devices if _alias_key(item['alias']) == key]
            visible = [item['alias'] for item in devices][:50]
            if len(matches) == 1:
                device = matches[0]
                self._resolved = self.fleet.entry(device['id'])
                result = {'status': 'ok', 'alias': device['alias'], 'device_id': device['id'],
                          'capabilities': device['capabilities'], 'motion_ready': device['motion_ready']}
                if not device['motion_ready']:
                    result['motion_unavailable_reason'] = device['motion_unavailable_reason']
            else:
                self._lookup_blocked = True
                result = {'status': 'ambiguous' if matches else 'not_found', 'aliases': visible,
                          'message': 'Ask the user to name a unique device in a new message. No hardware action can run in this turn.'}
            return SimpleNamespace(structured_content=result, is_error=False)
        if name not in WIRE_OPERATION or before_dispatch is None:
            raise PermissionError('An exact-target approval is required.')
        if name not in SERVO_OPERATIONS and set(arguments) != {'device_id'}:
            raise PermissionError('Unexpected device arguments.')
        before_dispatch()
        device = self._resolve_operation(name, arguments)
        entry = self.fleet.entry(device.id)
        payload = validate_motion_arguments(name, arguments) if name in SERVO_OPERATIONS else {}
        result = await self._run_job(name, arguments, before_dispatch, payload, device, self.fleet.client(entry))
        if result.structured_content['state'] == 'unconfirmed':
            self._uncertain = True
        return result

    def _read_photo(self, arguments):
        if arguments.keys() - {'alias'}:
            raise ValueError('Provide only the device name, if known.')
        alias = _alias_key(display_alias(arguments['alias'])) if 'alias' in arguments else None
        cid = self.conversation_id()
        sid = self.session_id()
        service = self.fleet.service
        saved = [
            job for job in reversed(service.list_jobs())
            if job.operation == 'device.image' and job.state == 'completed' and job.artifact is not None
            and (job.conversation_id == cid if cid else job.session_id == sid)
        ]
        job = next((item for item in saved if alias is None or _alias_key(item.alias) == alias), None)
        if job is None and saved:
            result = {
                'status': 'alias_not_found',
                'saved_photo_aliases': list(dict.fromkeys(item.alias for item in saved))[:10],
                'message': 'This chat has saved photos, but none match the supplied camera name.',
            }
        elif job is None:
            result = {'status': 'not_found', 'message': 'This chat has no saved photo.'}
        else:
            try:
                image = service.read_artifact(job.session_id, job.id, job.artifact)
            except (KeyError, ValueError):
                result = {'status': 'unavailable', 'message': 'The saved photo could not be read.'}
            else:
                if expose_photo(ModelPhoto(job.id, image, job.artifact.media_type)):
                    result = {'status': 'ok', 'photo_job_id': job.id, 'alias': job.alias,
                              'instruction': 'Use the attached image. If you cannot view it, say the saved photo could not be viewed.'}
                else:
                    result = {'status': 'unavailable', 'message': 'Inspect one saved photo per request.'}
        return SimpleNamespace(structured_content=result, is_error=False)

    def _progress(self, job):
        self.emit('progress', {'message': f'{job.operation} {job.state} on {job.alias}',
                               'device_job_id': job.id, 'device_job_state': job.state})
