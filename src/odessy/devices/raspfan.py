"""Exact-target RaspFan jobs over the registered, pinned OpenSSH connection."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from types import SimpleNamespace

from odessy.application.artifacts import MAX_IMAGE_BYTES, validate_png
from odessy.ssh.identity import read_identity, ssh_argv
from odessy.tools.ssh_executor import matching_keys
from odessy.tools.tool_contracts import tool_description
from .jobs import DeviceJob, DeviceReport
from .simulated import DeviceFleetServer, SimulatedFleet
from .raspfan_controller import Response, SERVO_OPERATIONS
from .servo_plan import validate_motion_arguments

CONTROLLER_COMMAND = 'python3 -B "$HOME/.odessy-raspfan-servo-v1/controller.py"'
MAX_WIRE = 360 * 1024
WIRE_OPERATION = {"device.status": "device.status", "device.image": "camera.capture", "servo.move": "servo.move", "servo.gesture": "servo.gesture"}


@dataclass(frozen=True)
class RaspFanDevice:
    id: str = "raspfan"
    alias: str = "RaspFan"
    generation: int = 1
    connected: bool = True
    names: tuple[str, ...] = ("RaspFan",)
    simulated: bool = False


class SshControllerClient:
    def __init__(self, connection, *, preflight=None):
        self.connection = connection
        self.preflight = preflight if preflight is not None else connection.server().preflight
        self.process = None
        self.directory = None
        self.spawn = asyncio.create_subprocess_exec

    def binding(self):
        c = self.connection
        self.preflight()
        value = {"connection_id": c.connection_id, "host": asdict(c.host),
                 "fingerprint": c.fingerprint, "keys": c.public_keys, "binary": c.binary,
                 "lease": id(c.lease)}
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

    async def open(self, expected):
        c = self.connection
        if self.binding() != expected:
            raise PermissionError("Device connection changed; review the target again")
        identity = await asyncio.to_thread(read_identity, c.host, ssh=c.binary)
        if (self.binding() != expected
                or c.fingerprint not in {fp for _, fp in identity.fingerprints}):
            raise PermissionError("Device SSH identity changed")
        keys = matching_keys(c.public_keys, c.fingerprint)
        if not keys:
            raise PermissionError("Device trusted public key is unavailable")
        self.directory = tempfile.TemporaryDirectory(prefix="odessy-raspfan-")
        known = Path(self.directory.name) / "known_hosts"
        endpoint = c.host.hostname if c.host.port == 22 else f"[{c.host.hostname}]:{c.host.port}"
        known.write_text("".join(f"{endpoint} {kind} {key}\n" for kind, key in keys), encoding="ascii")
        args = list(ssh_argv(replace(c.host, config_path=None), CONTROLLER_COMMAND, ssh=c.binary))
        args[1:1] = ["-F", "none", "-o", "HostName=" + c.host.hostname,
            "-o", "User=" + c.host.user, "-o", "PermitLocalCommand=no",
            "-o", "ProxyCommand=none", "-o", "ProxyJump=none", "-o", "ControlPath=none",
            "-o", "ForwardX11=no", "-o", 'UserKnownHostsFile="' + known.as_posix() + '"',
            "-o", "GlobalKnownHostsFile=none", "-o", "ConnectionAttempts=1"]
        for file in c.host.identity_files:
            args[1:1] = ["-i", file]
        env = None
        if c.lease is not None:
            index = next(i + 1 for i, value in enumerate(args[:-1])
                         if value == "-o" and args[i + 1] == "BatchMode=yes")
            args[index] = "BatchMode=no"
            args[1:1] = ["-o", "PreferredAuthentications=password", "-o", "PubkeyAuthentication=no",
                "-o", "KbdInteractiveAuthentication=no", "-o", "NumberOfPasswordPrompts=1"]
            env = c.lease.environment(c.askpass)
        self.process = await self.spawn(*args, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env, limit=MAX_WIRE + 1)
        c.processes.add(self.process)
        ready = await asyncio.wait_for(self.process.stdout.readline(), 10)
        if ready != b'{"ready": 1}\n' or self.binding() != expected:
            raise ConnectionError("Device controller did not become ready; nothing sent")

    def send(self, request):
        if self.process is None or self.process.returncode is not None or self.process.stdin.is_closing():
            raise ConnectionError("Device controller disconnected")
        self.process.stdin.write(json.dumps(request, allow_nan=False).encode() + b"\n")

    def cancel(self, operation_id):
        if self.process is None or self.process.returncode is not None:
            raise ConnectionError("Device controller disconnected")
        self.process.stdin.write(json.dumps({"cancel": operation_id}).encode() + b"\n")

    async def receive(self, timeout):
        raw = await asyncio.wait_for(self.process.stdout.readline(), timeout)
        if not raw.endswith(b"\n") or len(raw) > MAX_WIRE:
            raise ConnectionError("Device result missing or exceeds the wire limit")
        return json.loads(raw)

    async def close(self):
        if self.process is not None:
            if self.process.returncode is None:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
            await self.process.wait()
            self.connection.processes.discard(self.process)
            self.process = None
        if self.directory is not None:
            self.directory.cleanup()
            self.directory = None


class HybridTransport:
    def __init__(self, simulated):
        self.simulated = simulated
        self.pending = {}
        self.active = {}

    def dispatch(self, job):
        if job.id not in self.pending and self.simulated is not None:
            return self.simulated.dispatch(job)
        client, request = self.pending.pop(job.id)
        self.active[job.id] = client
        client.send(request)

    def cancel(self, job):
        if job.id not in self.active and self.simulated is not None:
            return self.simulated.cancel(job)
        if job.operation in SERVO_OPERATIONS and job.id in self.active:
            self.active[job.id].cancel(job.id)
        # Status and camera v1 have no cancellation acknowledgement.

    def __getattr__(self, name):
        return getattr(self.simulated, name)


class RaspFanFleet(SimulatedFleet):
    model_label = "Device preview router (real RaspFan; simulated Atlas and Nova)"

    def __init__(self, database, connection, *, client_factory=SshControllerClient):
        super().__init__(database, latency=.25, timeout=25, include_laptop=True)
        self.connection, self.client_factory = connection, client_factory
        self.devices["raspfan"] = RaspFanDevice()
        self.transport = HybridTransport(self.transport)
        self.service.transport = self.transport
        self.preview_identity = {"preview": "raspfan-v1", "fingerprint": connection.fingerprint}

    def resolve(self, arguments):
        if set(arguments) & {'moves', 'gesture', 'repeats'}:
            if arguments.get('device_id') != 'raspfan':
                raise PermissionError('Servo motion requires the registered RaspFan')
            operation = 'servo.move' if 'moves' in arguments else 'servo.gesture'
            validate_motion_arguments(operation, arguments)
            return super().resolve({'device_id': 'raspfan'})
        return super().resolve(arguments)

    def inventory(self):
        result = super().inventory()
        for item in result:
            if item["id"] == "raspfan":
                item.update(simulated=self.devices["raspfan"].simulated, connected=item["connected"] and not self.connection.revoked)
        return result

    def servo_request(self, text, selected=None):
        from .servo_simulation import servo_request
        return servo_request(self, text, selected)

    def server_factory(self, *args, **kwargs):
        return RaspFanServer(*args, **kwargs)


class RaspFanServer(DeviceFleetServer):
    async def list_tools(self):
        from odessy.tools.tool_contracts import DEVICE_SCHEMAS
        tools = await super().list_tools()
        tools.append(SimpleNamespace(name='servo.move', inputSchema=DEVICE_SCHEMAS['servo.move'],
            description='Move the registered RaspFan camera mount after one exact-target approval. '
            'Preserve the ordered directions and positive step counts, never combine or cancel opposite moves. '
            'Ask which device if ambiguous. Typed and voice transcripts use this same tool. '
            'No calibration, pulse or pin arguments. Unconfirmed means never retry.'))
        tools.append(SimpleNamespace(name='servo.gesture', inputSchema=DEVICE_SCHEMAS['servo.gesture'],
            description=tool_description('servo.gesture')))
        return tools

    def execution_identity(self, arguments):
        if arguments.get("device_id") != "raspfan":
            return super().execution_identity(arguments)
        device = self.fleet.resolve(arguments)
        c = self.fleet.connection
        binding = self.fleet.client_factory(c).binding()
        return {"host": device.alias, "device_id": device.id, "alias": device.alias,
            "generation": device.generation, "session_id": self.session_id(), "simulated": device.simulated,
            "connection_id": c.connection_id, "fingerprint": c.fingerprint,
            "address": c.host.hostname, "user": c.host.user, "port": c.host.port,
            "connection_binding": binding, "controller_version": 1}

    async def call_tool(self, name, arguments, *, before_dispatch=None):
        if arguments.get("device_id") != "raspfan":
            if name in SERVO_OPERATIONS:
                raise PermissionError('Servo motion requires the registered RaspFan')
            return await super().call_tool(name, arguments, before_dispatch=before_dispatch)
        if name not in WIRE_OPERATION or before_dispatch is None:
            raise PermissionError("An exact-target approval is required")
        if name not in SERVO_OPERATIONS and set(arguments) != {'device_id'}:
            raise PermissionError('Unexpected device arguments')
        before_dispatch()
        payload = validate_motion_arguments(name, arguments) if name in SERVO_OPERATIONS else {}
        device = self.fleet.resolve(arguments)
        client = self.fleet.client_factory(self.fleet.connection)
        return await self._run_job(name, arguments, before_dispatch, payload, device, client)

    def _resolve_operation(self, name, arguments):
        return self.fleet.resolve(arguments)

    async def _run_job(self, name, arguments, before_dispatch, payload, device, client):
        expected = client.binding()
        job = None
        try:
            # Login/controller readiness has no hardware effect. Approval is checked
            # again after this await and immediately before the durable send boundary.
            await client.open(expected)
            before_dispatch()
            if client.binding() != expected or self._resolve_operation(name, arguments) != device:
                raise PermissionError("Device target changed before dispatch")
            requested = ({'requested_moves': payload['moves']} if name == 'servo.move'
                         else {'requested_gesture': payload} if name == 'servo.gesture' else {})
            service = self.fleet.service
            job = service.admit(DeviceJob(uuid.uuid4().hex, self.session_id(), device.id, device.alias,
                device.generation, name, conversation_id=self.conversation_id(),
                result=requested or None, turn_id=self.recorded_turn_id()), timeout=self.fleet.timeout)
            request = {"version": 1, "operation_id": job.id, "operation": WIRE_OPERATION[name],
                       "deadline": time.time() + self.fleet.timeout,
                       "arguments": payload}
            self.fleet.transport.pending[job.id] = (client, request)
            job = service.dispatch(job.session_id, job.id)
            self._progress(job)
            if job.state == "running":
                response = await client.receive(self.fleet.timeout)
                if client.binding() != expected:
                    raise ConnectionError("Device connection changed after dispatch")
                try:
                    response = Response.parse(response, operation_id=job.id, operation=WIRE_OPERATION[name])
                except (ValueError, TypeError) as error:
                    raise ConnectionError("Device response identity is unconfirmed") from error
                try:
                    image = None
                    encoded = response.image_b64
                    if name == "device.image" and response.outcome == "completed":
                        if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
                            raise ValueError("Invalid or oversized image")
                        image = base64.b64decode(encoded, validate=True)
                        validate_png(image, "image/png")
                    elif encoded is not None:
                        raise ValueError("Unexpected image result")
                    response.result.update(requested)
                    job = service.report(device.id, DeviceReport(job.id, job.session_id, device.id,
                        job.generation, response.outcome, result=response.result, image=image))
                except (ValueError, TypeError):
                    job = service.report(device.id, DeviceReport(job.id, job.session_id, device.id,
                        job.generation, "failed", result={"error": "Device returned an invalid or oversized result"}))
        except asyncio.CancelledError:
            if job is not None:
                service = self.fleet.service
                service.cancel(job.session_id, job.id)
                try:
                    if name not in SERVO_OPERATIONS:
                        raise ConnectionError('No cancellation protocol for this operation')
                    data = await asyncio.shield(client.receive(3))
                    response = Response.parse(data, operation_id=job.id, operation=WIRE_OPERATION[name])
                    if client.binding() != expected:
                        raise ConnectionError('Target changed during cancellation')
                    response.result.update(requested)
                    confirmed = service.report(device.id, DeviceReport(job.id, job.session_id, device.id,
                        job.generation, response.outcome, result=response.result))
                    self._progress(confirmed)
                except Exception:
                    service.disconnect(device.id, generation=job.generation, job_id=job.id,
                        reason="Chat stopped after dispatch; device outcome unknown")
            raise
        except Exception:
            if job is None:
                raise
            self.fleet.service.disconnect(device.id, generation=job.generation, job_id=job.id,
                reason="Contact lost after dispatch; device outcome unknown; not retried")
            job = self.fleet.service.get(job.session_id, job.id)
        finally:
            if job is not None:
                self.fleet.transport.pending.pop(job.id, None)
                self.fleet.transport.active.pop(job.id, None)
            await client.close()
        self._progress(job)
        return SimpleNamespace(structured_content={"status": "ok" if job.state == "completed" else job.state,
                                                   **asdict(job)}, is_error=False)

    def _progress(self, job):
        if job.device_id != "raspfan":
            return super()._progress(job)
        self.emit("progress", {"message": f"{job.operation} {job.state} on RaspFan · {'simulated' if self.fleet.devices['raspfan'].simulated else 'real device'}",
                              "device_job_id": job.id, "device_job_state": job.state})
