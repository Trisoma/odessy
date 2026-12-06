"""Opt-in laptop simulation. No device provider or hardware transport is registered."""
from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import asdict, replace
from types import SimpleNamespace
from typing import Callable

from odessy.application.artifacts import ArtifactStore
from odessy.runtime.types import FinalResponse, ToolRequest

from .job_simulator import SimulatedDeviceTransport
from .jobs import DeviceJob, DeviceJobService

OPERATIONS = ('device.status', 'device.image')


class SimulatedFleet:
    def __init__(self, database=':memory:', *, latency=0.25, timeout=30, clock=None):
        self.transport = SimulatedDeviceTransport()
        self.devices = self.transport.devices
        self.service = DeviceJobService(ArtifactStore(database), self.transport,
                                        **({'clock': clock} if clock is not None else {}))
        self.transport.service = self.service
        self.latency, self.timeout = latency, timeout
        self.confirm_cancellation = True

    @property
    def jobs(self):
        return self.service.list_jobs()

    def close(self):
        self.service.artifacts.close()

    def resolve(self, arguments):
        if set(arguments) != {'device_id'}:
            raise PermissionError('A simulated operation requires exactly one device_id.')
        if not isinstance(arguments['device_id'], str):
            raise PermissionError('device_id must be a string')
        device = self.devices.get(arguments['device_id'])
        if device is None:
            raise PermissionError('Unknown simulated device: ' + str(arguments['device_id']))
        if not device.connected:
            raise PermissionError(f'{device.alias} ({device.id}) is disconnected. No other device was used.')
        return device

    def set_connected(self, device_id: str, connected: bool):
        device = self.devices[device_id]
        if device.connected == connected:
            return
        self.devices[device_id] = replace(device, connected=connected, generation=device.generation + 1)
        if not connected:
            self.service.disconnect(device_id, generation=device.generation)


class DeviceFleetServer:
    prefix = ''

    def __init__(self, fleet: SimulatedFleet, session_id: Callable[[], str], emit=None, conversation_id=None):
        self.fleet, self.session_id = fleet, session_id
        self.emit = emit or (lambda *_: None)
        self.conversation_id = conversation_id or (lambda: None)

    def execution_identity(self, arguments):
        device = self.fleet.resolve(arguments)
        return {'host': device.alias, 'device_id': device.id, 'alias': device.alias,
                'generation': device.generation, 'session_id': self.session_id(), 'simulated': True}

    async def list_tools(self):
        from odessy.tools.tool_contracts import TOOL_REQUEST_SCHEMAS
        devices = ', '.join(f'{d.alias} = {d.id}' for d in self.fleet.devices.values())
        return [SimpleNamespace(name=name,
            description=f'{name} on a simulated device after exact-target approval. {devices}',
            inputSchema=TOOL_REQUEST_SCHEMAS[name]) for name in OPERATIONS]

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        if name not in OPERATIONS:
            raise ValueError('Unknown device operation')
        if before_dispatch is None:
            raise PermissionError('An exact-target approval is required before dispatch')
        # Authority and exact identity are checked without an intervening await.
        before_dispatch()
        device = self.fleet.resolve(arguments)
        service = self.fleet.service
        job = service.admit(DeviceJob(uuid.uuid4().hex, self.session_id(), device.id, device.alias,
                                      device.generation, name, conversation_id=self.conversation_id()), timeout=self.fleet.timeout)
        job = service.dispatch(job.session_id, job.id)
        if job.state == 'running':
            self._progress(job)
            ready = asyncio.get_running_loop().time() + self.fleet.latency
            try:
                while job.state == 'running':
                    if job.cancel_requested and self.fleet.confirm_cancellation:
                        job = self.fleet.transport.confirm_cancel(job)
                        break
                    remaining = ready - asyncio.get_running_loop().time()
                    if remaining <= 0 and not job.cancel_requested:
                        job = self.fleet.transport.complete(job)
                        break
                    await asyncio.sleep(0.01)
                    job = service.get(job.session_id, job.id)
            except asyncio.CancelledError:
                service.cancel(job.session_id, job.id)
                service.disconnect(job.device_id, generation=job.generation, job_id=job.id,
                                   reason='Chat stopped after dispatch; device outcome unknown')
                raise
        self._progress(job)
        return SimpleNamespace(structured_content={'status': 'ok' if job.state == 'completed' else job.state,
                                                   **asdict(job)}, is_error=False)

    def _progress(self, job):
        self.emit('progress', {'message': f'{job.operation} {job.state} on {job.alias} ({job.device_id}) · simulated',
                               'device_job_id': job.id, 'device_job_state': job.state})


class DeviceFixtureModel:
    """Explicit fixture routing; it does not claim live-model target selection."""
    model = 'Simulated device fixture (no live model)'

    def __init__(self, fleet):
        self.fleet = fleet

    def propose(self, user_text, **kwargs):
        text = user_text.lower()
        matches = [d for d in self.fleet.devices.values()
                   if re.search(r'\b' + re.escape(d.alias) + r'\b', text) or d.id in text]
        if len(matches) != 1:
            return ToolRequest('user.ask', {'question': 'Which simulated device should I check?',
                'choices': [d.alias for d in self.fleet.devices.values()], 'allow_free_text': False})
        device = matches[0]
        if not device.connected:
            return FinalResponse(f'{device.alias} ({device.id}) is disconnected. No job ran and no other device was used. [Fixture routing]')
        operation = 'device.image' if re.search(r'\b(?:image|photo|png)\b', text) else 'device.status'
        return ToolRequest(operation, {'device_id': device.id})

    def respond_to_observation(self, user_text, observation):
        result = observation.result
        if observation.request.name == 'user.ask':
            if result.get('status') != 'ok':
                return FinalResponse('No device selected. No job ran.')
            operation = 'image' if re.search(r'\b(?:image|photo|png)\b', user_text.lower()) else 'status'
            return self.propose(f"{result.get('answer', '')} {operation}")
        operation = observation.request.name
        if not result.get('id'):
            return FinalResponse(f"{operation} did not run: " + str(result.get('reason') or result.get('error') or result))
        summary = f"{operation} {result['state']} on {result['alias']} ({result['device_id']})."
        if result.get('artifact'):
            artifact = result['artifact']
            summary += f"\nImage: {artifact['artifact_id']} ({artifact['media_type']}, {artifact['byte_size']} bytes)."
        elif result.get('status') == 'ok':
            summary += f"\nSimulated result: health={result['result']['health']}, connected=true."
        elif result.get('reason'):
            summary += f"\n{result['reason']}."
        return FinalResponse(f"{summary}\nJob: {result['id']} · session: {result['session_id']} · "
                             f"generation: {result['generation']}.\n[Fixture routing; no live model]")
