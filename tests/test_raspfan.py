import asyncio
import base64
import time
from types import SimpleNamespace

import pytest

from odessy.devices.job_simulator import fixture_png
from odessy.devices.raspfan import RaspFanFleet, RaspFanServer
from odessy.devices.raspfan_controller import Request


class FakeSsh:
    instances = []
    mode = "ok"
    image = fixture_png()

    def __init__(self, connection):
        self.connection = connection
        self.sent = []
        self.closed = False
        self.instances.append(self)

    def binding(self):
        if self.connection.revoked:
            raise PermissionError("Disconnected")
        return self.connection.connection_id

    async def open(self, expected):
        if self.mode == "before":
            raise ConnectionError("Disconnected before sending")
        if self.mode == "change":
            self.connection.connection_id = "changed"

    def send(self, request):
        self.sent.append(request)
        if self.mode == "send":
            raise ConnectionError("Write outcome unknown")

    async def receive(self, timeout):
        if self.mode == "after":
            raise ConnectionError("Disconnected after dispatch")
        request = self.sent[-1]
        return {"version": 1, "operation_id": request["operation_id"],
            "operation": request["operation"], "outcome": "completed",
            "result": {"hostname": "RaspFan", "camera_available": True, "simulated": False},
            "image_b64": base64.b64encode(self.image).decode() if request["operation"] == "camera.capture" else None}

    async def close(self):
        self.closed = True


@pytest.fixture
def fleet(tmp_path):
    FakeSsh.instances = []
    FakeSsh.mode, FakeSsh.image = "ok", fixture_png()
    connection = SimpleNamespace(revoked=False, connection_id="verified", fingerprint="SHA256:test",
                                 host=SimpleNamespace(hostname="raspfan", user="JFan", port=22))
    value = RaspFanFleet(tmp_path / "jobs.sqlite", connection, client_factory=FakeSsh)
    yield value
    value.close()


def server(fleet):
    return RaspFanServer(fleet, lambda: "session", conversation_id=lambda: "chat")


def invoke(fleet, name="device.status", approve=lambda: None):
    return asyncio.run(server(fleet).call_tool(name, {"device_id": "raspfan"}, before_dispatch=approve))


def test_approval_mismatch_sends_nothing(fleet):
    def mismatch():
        raise PermissionError("Approval identity changed")
    with pytest.raises(PermissionError):
        invoke(fleet, approve=mismatch)
    assert not FakeSsh.instances and not fleet.jobs


def test_target_change_during_login_sends_nothing(fleet):
    FakeSsh.mode = "change"
    with pytest.raises(PermissionError):
        invoke(fleet)
    assert not FakeSsh.instances[-1].sent and not fleet.jobs
    assert FakeSsh.instances[-1].closed


def test_disconnect_before_dispatch_is_not_unknown(fleet):
    FakeSsh.mode = "before"
    with pytest.raises(ConnectionError):
        invoke(fleet)
    assert not fleet.jobs and not FakeSsh.instances[-1].sent


@pytest.mark.parametrize("mode", ["after", "send"])
def test_disconnect_after_dispatch_persists_unconfirmed_without_retry(fleet, mode):
    FakeSsh.mode = mode
    result = invoke(fleet).structured_content
    assert result["state"] == "unconfirmed" and result["dispatched"]
    assert len(FakeSsh.instances) == 1 and len(FakeSsh.instances[0].sent) == 1
    assert fleet.service.get("session", result["id"]).state == "unconfirmed"
    assert not fleet.transport.pending


@pytest.mark.parametrize("image", [b"not a png", b"x" * (256 * 1024 + 1)])
def test_reject_invalid_or_oversized_image(fleet, image):
    FakeSsh.image = image
    result = invoke(fleet, "device.image").structured_content
    assert result["state"] == "failed" and result["artifact"] is None
    assert len(FakeSsh.instances[0].sent) == 1


def test_image_stored_and_reopened_by_owner_only(fleet, tmp_path):
    result = invoke(fleet, "device.image").structured_content
    assert result["state"] == "completed"
    job = fleet.jobs[-1]
    assert job.operation == "device.image" and job.conversation_id == "chat"
    assert FakeSsh.instances[0].sent[0]["operation"] == "camera.capture"
    assert fleet.service.read_artifact("session", job.id, job.artifact) == fixture_png()
    reopened = RaspFanFleet(tmp_path / "jobs.sqlite", fleet.connection, client_factory=FakeSsh)
    try:
        assert reopened.service.read_artifact("session", job.id, job.artifact) == fixture_png()
        with pytest.raises(KeyError):
            reopened.service.read_artifact("other", job.id, job.artifact)
        assert len(FakeSsh.instances) == 1
    finally:
        reopened.close()


def test_both_simulated_devices_still_work(fleet):
    async def run():
        for identity in ("sim-atlas-001", "sim-nova-002"):
            result = await server(fleet).call_tool("device.image", {"device_id": identity}, before_dispatch=lambda: None)
            assert result.structured_content["state"] == "completed"
    asyncio.run(run())
    assert not FakeSsh.instances
    inventory = {d["id"]: d for d in fleet.inventory()}
    assert inventory["raspfan"]["simulated"] is False
    assert inventory["sim-atlas-001"]["simulated"] is True


@pytest.mark.parametrize("changes", [{"operation": "servo.pan"}, {"arguments": {"path": "C:/test"}},
    {"deadline": time.time() - 1}, {"deadline": float("inf")}, {"version": True},
    {"operation_id": "arbitrary command"}])
def test_controller_rejects_unsupported_requests(changes):
    value = {"version": 1, "operation_id": "a" * 32, "operation": "device.status",
             "deadline": time.time() + 20, "arguments": {}}
    with pytest.raises(ValueError):
        Request.parse({**value, **changes})


def test_status_does_not_capture(monkeypatch):
    from odessy.devices import raspfan_controller as controller
    calls = []
    monkeypatch.setattr(controller, "camera_binary", lambda: "/usr/bin/rpicam-still")
    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=b"0 : ov5647", stderr=b"")
    monkeypatch.setattr(controller.subprocess, "run", run)
    request = Request.parse({"version": 1, "operation_id": "a" * 32, "operation": "device.status",
                             "deadline": time.time() + 20, "arguments": {}})
    result, image = controller.execute(request)
    assert image is None and result["camera_available"] and result["camera"] == "ov5647"
    assert calls == [["/usr/bin/rpicam-still", "--list-cameras"]]


def test_chat_approvals_results_and_saved_history(fleet, tmp_path, monkeypatch):
    import httpx
    from odessy.devices.preview import create_preview_app
    monkeypatch.setenv("ODESSY_RUNTIME_ENGINE", "legacy")
    monkeypatch.setenv("ODESSY_DEPLOYMENT", "single")
    monkeypatch.setenv("ODESSY_SESSION_STATE_DIR", str(tmp_path / "sessions"))

    async def run():
        app = create_preview_app(tmp_path, "test-token", fleet=fleet)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="http://test", headers={"Authorization": "Bearer test-token"}) as client:
                created = (await client.post("/v1/sessions")).json()
                sid, cid = created["id"], created["conversation_id"]
                route = "/v1/sessions/" + sid
                for text, operation in [("How's RaspFan?", "device.status"),
                                         ("Take a photo with RaspFan", "device.image")]:
                    assert (await client.post(route + "/turns", json={"text": text})).status_code == 202
                    controller = app.state.sessions[sid]
                    for _ in range(500):
                        plan = next((p for p in controller.interactions.pending if p["kind"] == "approval"), None)
                        if plan:
                            break
                        await asyncio.sleep(.01)
                    assert plan
                    target = plan["target_identity"]
                    assert target["device_id"] == "raspfan" and target["session_id"] == sid
                    assert target["fingerprint"] == "SHA256:test" and target["simulated"] is False
                    assert plan["operation"] == operation and plan["arguments"] == {"device_id": "raspfan"}
                    if operation == "device.status":
                        assert not any(c.sent for c in FakeSsh.instances)
                    response = await client.post(route + "/approvals/" + plan["id"], json={"approved": True})
                    assert response.status_code == 200
                    await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                    assert fleet.jobs[-1].state == "completed"
                assert sum(len(c.sent) for c in FakeSsh.instances) == 2
                history = (await client.get(route)).json()["history"]
                assert "RaspFan" in history[0]["assistant"]
                assert "Camera available: True" in history[0]["assistant"]
                image = fleet.jobs[-1]
                artifact = f"/v1/conversations/{cid}/device-jobs/{image.id}/artifacts/{image.artifact.artifact_id}"
                assert (await client.get(artifact)).content == fixture_png()
                assert (await client.delete(route)).status_code == 204
                saved = (await client.get("/v1/conversations/" + cid)).json()
                response = await client.post(f"/v1/conversations/{cid}/resume", json={"expected_revision": saved["revision"]})
                assert response.status_code == 200, response.text
                assert (await client.get(artifact)).content == fixture_png()
                assert len((await client.get(f"/v1/conversations/{cid}/device-jobs")).json()["jobs"]) == 2
                assert sum(len(c.sent) for c in FakeSsh.instances) == 2
    asyncio.run(run())


@pytest.mark.parametrize("field", ["connection_id", "fingerprint", "hostname", "generation"])
def test_approval_rejects_changed_registered_identity(fleet, tmp_path, monkeypatch, field):
    import httpx
    from dataclasses import replace
    from odessy.devices.preview import create_preview_app
    monkeypatch.setenv("ODESSY_RUNTIME_ENGINE", "legacy")
    monkeypatch.setenv("ODESSY_DEPLOYMENT", "single")

    async def run():
        app = create_preview_app(tmp_path, "test-token", fleet=fleet)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="http://test", headers={"Authorization": "Bearer test-token"}) as client:
                sid = (await client.post("/v1/sessions")).json()["id"]
                route = "/v1/sessions/" + sid
                assert (await client.post(route + "/turns", json={"text": "RaspFan status"})).status_code == 202
                for _ in range(500):
                    plan = next((p for p in app.state.sessions[sid].interactions.pending if p["kind"] == "approval"), None)
                    if plan:
                        break
                    await asyncio.sleep(.01)
                assert plan
                if field == "generation":
                    fleet.devices["raspfan"] = replace(fleet.devices["raspfan"], generation=2)
                elif field == "hostname":
                    fleet.connection.host.hostname = "another-device"
                else:
                    setattr(fleet.connection, field, "changed")
                assert (await client.post(route + "/approvals/" + plan["id"], json={"approved": True})).status_code == 200
                await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                assert not fleet.jobs and not any(c.sent for c in FakeSsh.instances)
    asyncio.run(run())


def test_unknown_outcome_survives_service_restart(fleet, tmp_path):
    FakeSsh.mode = "after"
    result = invoke(fleet).structured_content
    reopened = RaspFanFleet(tmp_path / "jobs.sqlite", fleet.connection, client_factory=FakeSsh)
    try:
        assert reopened.service.get("session", result["id"]).state == "unconfirmed"
        assert sum(len(c.sent) for c in FakeSsh.instances) == 1
    finally:
        reopened.close()


def test_ssh_pins_endpoint_and_key_and_sends_only_typed_stdin(monkeypatch):
    import hashlib
    from odessy.ssh.identity import SshHost, SshIdentity
    from odessy.tools.ssh_executor import SshExecutionConnection, add, disconnect
    from odessy.devices.raspfan import SshControllerClient, CONTROLLER_COMMAND
    key = base64.b64encode(b"public-test-key").decode()
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(b"public-test-key").digest()).decode().rstrip("=")
    host = SshHost("JFan@RaspFan", "raspfan.local", "JFan", identity_files=("C:/keys/id_ed25519",))
    connection = SshExecutionConnection(host, "RaspFan", fingerprint, public_keys=(("ssh-ed25519", key),))
    add(connection)
    monkeypatch.setattr("odessy.devices.raspfan.read_identity", lambda *a, **k:
        SshIdentity(host, (("ssh-ed25519", fingerprint),), public_keys=connection.public_keys))
    sent = []
    class Input:
        def is_closing(self): return False
        def write(self, data): sent.append(data)
    class Process:
        returncode = None
        stdin = Input()
        stdout = None
        def kill(self): self.returncode = 0
        async def wait(self): return self.returncode
    async def run():
        client = SshControllerClient(connection)
        process = Process()
        process.stdout = asyncio.StreamReader()
        process.stdout.feed_data(b'{"ready": 1}\n')
        captured = []
        async def spawn(*args, **kwargs):
            captured.extend(args)
            return process
        client.spawn = spawn
        try:
            await client.open(client.binding())
            assert captured[-1] == CONTROLLER_COMMAND
            for option in ["StrictHostKeyChecking=yes", "UpdateHostKeys=no", "HostName=raspfan.local",
                           "User=JFan", "ProxyCommand=none", "ProxyJump=none", "PermitLocalCommand=no"]:
                assert option in captured
            assert captured[1:3] == ["-i", "C:/keys/id_ed25519"]
            trust = next(v.split("=", 1)[1].strip('"') for v in captured if v.startswith("UserKnownHostsFile="))
            from pathlib import Path
            assert Path(trust).read_text() == f"raspfan.local ssh-ed25519 {key}\n"
            request = {"version": 1, "operation_id": "a" * 32, "operation": "device.status",
                       "deadline": time.time() + 20, "arguments": {}}
            client.send(request)
            assert __import__("json").loads(sent[0]) == request
            assert request["operation_id"] not in " ".join(captured)
        finally:
            await client.close()
        assert not connection.processes and process.returncode == 0
    try:
        asyncio.run(run())
    finally:
        disconnect(connection.connection_id)
