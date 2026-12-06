"""Opt-in laptop simulation. No device provider or hardware transport is registered."""
from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import asdict, dataclass, replace
from types import SimpleNamespace
from typing import Callable, Literal

from odessy.runtime.types import FinalResponse, ToolRequest


@dataclass(frozen=True)
class Device:
    id: str
    alias: str
    generation: int = 1
    connected: bool = True
    simulated: bool = True


@dataclass(frozen=True)
class Operation:
    name: str = 'device.status'
    read_only: bool = True


@dataclass(frozen=True)
class DeviceStatus:
    connected: bool = True
    health: Literal['ok'] = 'ok'
    simulated: bool = True


@dataclass(frozen=True)
class DeviceJob:
    id: str
    session_id: str
    device_id: str
    alias: str
    generation: int
    operation: str
    state: Literal['running', 'completed']
    result: DeviceStatus | None = None


class SimulatedFleet:
    def __init__(self):
        self.devices = {d.id: d for d in (
            Device('sim-atlas-001', 'atlas'), Device('sim-nova-002', 'nova'))}
        self.jobs: list[DeviceJob] = []

    def resolve(self, arguments):
        if set(arguments) != {'device_id'}:
            raise PermissionError('device.status requires exactly one device_id; never guess a target.')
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
        self.devices[device_id] = replace(device, connected=connected, generation=device.generation + 1)


class DeviceFleetServer:
    prefix = ''

    def __init__(self, fleet: SimulatedFleet, session_id: Callable[[], str], emit=None):
        self.fleet, self.session_id = fleet, session_id
        self.emit = emit or (lambda *_: None)

    def execution_identity(self, arguments):
        device = self.fleet.resolve(arguments)
        return {'host': device.alias, 'device_id': device.id, 'alias': device.alias,
                'generation': device.generation, 'session_id': self.session_id(), 'simulated': True}

    async def list_tools(self):
        from odessy.tools.tool_contracts import TOOL_REQUEST_SCHEMAS
        devices = ', '.join(f'{d.alias} = {d.id}' for d in self.fleet.devices.values())
        return [SimpleNamespace(name='device.status',
            description='Read simulated device status after exact-target approval. ' + devices,
            inputSchema=TOOL_REQUEST_SCHEMAS['device.status'])]

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        if name != 'device.status':
            raise ValueError('Unknown device operation')
        # The existing approval plan rechecks identity, session and arguments here.
        # No await may separate that check from admitting this exact device job.
        if before_dispatch is None:
            raise PermissionError('An exact-target approval is required before dispatch')
        before_dispatch()
        device = self.fleet.resolve(arguments)
        job = DeviceJob(uuid.uuid4().hex, self.session_id(), device.id, device.alias,
                        device.generation, Operation().name, 'running')
        self.fleet.jobs.append(job)
        self.emit('progress', {'message': f'device.status running on {device.alias} ({device.id}) · simulated'})
        await asyncio.sleep(0.25)
        result = DeviceStatus()
        job = replace(job, state='completed', result=result)
        index = next(i for i, existing in enumerate(self.fleet.jobs) if existing.id == job.id)
        self.fleet.jobs[index] = job
        self.emit('progress', {'message': f'device.status completed on {device.alias} ({device.id}) · health: ok · simulated'})
        return SimpleNamespace(structured_content={'status': 'ok', **asdict(job)}, is_error=False)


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
        return ToolRequest('device.status', {'device_id': device.id})

    def respond_to_observation(self, user_text, observation):
        result = observation.result
        if observation.request.name == 'user.ask':
            if result.get('status') != 'ok':
                return FinalResponse('No device selected. No job ran.')
            return self.propose(result.get('answer', ''))
        if result.get('status') != 'ok':
            return FinalResponse('device.status did not run: ' + str(result.get('reason') or result.get('error') or result))
        return FinalResponse(f"device.status completed on {result['alias']} ({result['device_id']}).\n"
            f"Simulated result: health={result['result']['health']}, connected=true.\n"
            f"Job: {result['id']} · session: {result['session_id']} · generation: {result['generation']}.\n[Fixture routing; no live model]")
