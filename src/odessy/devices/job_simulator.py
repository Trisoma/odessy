"""Deterministic two-device transport. Opt-in only; never touches hardware."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from .jobs import DeviceJob, DeviceReport


def fixture_png() -> bytes:
    def chunk(kind, payload):
        return (struct.pack('>I', len(payload)) + kind + payload
                + struct.pack('>I', zlib.crc32(kind + payload) & 0xffffffff))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\x24\x96\xdc\xff')) + chunk(b'IEND', b''))


@dataclass
class SimulatedDevice:
    id: str
    alias: str
    generation: int = 1
    connected: bool = True
    names: tuple[str, ...] = ()


class SimulatedDeviceTransport:
    def __init__(self):
        self.devices = {d.id: d for d in (SimulatedDevice('sim-atlas-001', 'atlas', names=('Pi', 'Raspberry Pi')),
                                         SimulatedDevice('sim-nova-002', 'nova'))}
        self.dispatched: list[DeviceJob] = []
        self.cancel_requests: list[DeviceJob] = []
        self.service = None
        self.fail_send = False
        self.fail_cancel = False

    def _check(self, job):
        device = self.devices[job.device_id]
        if not device.connected or device.generation != job.generation:
            raise ConnectionError('Simulated device is unavailable')
        return device

    def dispatch(self, job):
        if job.operation not in ('device.status', 'device.image'):
            raise ValueError('Unknown simulated operation')
        self._check(job)
        if self.fail_send:
            raise ConnectionError('Simulated send outcome unknown')
        self.dispatched.append(job)

    def cancel(self, job):
        self._check(job)
        if self.fail_cancel:
            raise ConnectionError('Simulated cancellation send failed')
        self.cancel_requests.append(job)

    def status_result(self, job):
        if job.device_id == 'local-laptop':
            import platform
            return {'connected': True, 'health': 'ok', 'simulated': False,
                    'hostname': platform.node(), 'system': platform.system()}
        return {'connected': True, 'health': 'ok', 'simulated': True}

    def complete(self, job, *, image=False):
        return self.service.report(job.device_id, DeviceReport(
            job.id, job.session_id, job.device_id, job.generation, 'completed',
            result=self.status_result(job), image=fixture_png() if image or job.operation == 'device.image' else None,
            display_name='../../device-supplied-name.png'))

    def confirm_cancel(self, job):
        return self.service.report(job.device_id, DeviceReport(
            job.id, job.session_id, job.device_id, job.generation, 'cancelled'))

    def disconnect(self, device_id):
        device = self.devices[device_id]
        device.connected = False
        return self.service.disconnect(device.id, generation=device.generation)
