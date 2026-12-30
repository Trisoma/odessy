from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import threading
import time
import uuid

import httpx
import pytest

from odessy.application.desktop_voice import DesktopVoice
from odessy.devices.preview import create_preview_app
from odessy.devices.raspfan import RaspFanServer
from odessy.devices.raspfan_controller import Request
from odessy.devices.servo_controller import ServoController
from odessy.devices.servo_plan import validate_config, validate_gesture
from odessy.devices.servo_simulation import (
    EXAMPLE_CONFIG, ServoSimulationFleet, SimulatedPulseDriver, SimulatedServoClient,
)
from odessy.devices.simulated import DeviceFixtureModel


REFERENCE = {"pan": 1500, "tilt": 1500}
NOD_TWICE = {"gesture": "nod", "repeats": 2}
TEXT = "RaspFan, nod twice."
NOD_WIDTHS = [1510, 1500, 1490, 1500, 1510, 1500, 1490, 1500, 1510, 1500]
MOVE = [{"direction": "left", "steps": 1}]


@pytest.fixture
def mount(tmp_path):
    (tmp_path / "servo-config.json").write_text(json.dumps(EXAMPLE_CONFIG))
    driver = SimulatedPulseDriver()
    controller = ServoController(tmp_path, driver=driver, boot_id="gesture-test", sleep=lambda _: None)
    controller.reference(REFERENCE, supervised=True)
    return controller, driver


def gesture(controller, args=NOD_TWICE, *, cancelled=lambda: False, disconnected=lambda: False, operation_id=None):
    return controller.gesture(operation_id or uuid.uuid4().hex, args, cancelled, disconnected)


@pytest.mark.parametrize("name, count, pin", [("nod", 2, 22), ("shake", 1, 17)])
def test_axis_pattern_returns_to_supervised_reference(mount, name, count, pin):
    controller, driver = mount
    outcome, result = gesture(controller, {"gesture": name, "repeats": count})
    assert outcome == "completed"
    assert driver.pulses == [(pin, width) for width in NOD_WIDTHS * count]
    assert result["position"] == REFERENCE
    assert result["completed_repeats"] == count
    assert result["pwm_off_confirmed"] and driver.off_count == 1


def test_gesture_respects_reversed_direction_mapping(mount):
    controller, driver = mount
    config = copy.deepcopy(EXAMPLE_CONFIG)
    config["axes"]["tilt"]["positive_direction"] = "down"
    (controller.directory / "servo-config.json").write_text(json.dumps(config))
    controller.reference(REFERENCE, supervised=True)
    outcome, result = gesture(controller, {"gesture": "nod", "repeats": 1})
    assert outcome == "completed" and result["position"] == REFERENCE
    assert driver.pulses == [(22, 3000 - p) for p in NOD_WIDTHS]


def test_gesture_from_moved_position_reuses_calibrated_steps(mount):
    controller, driver = mount
    controller.run(uuid.uuid4().hex, MOVE, lambda: False)
    driver.pulses.clear()
    outcome, result = gesture(controller, {"gesture": "shake", "repeats": 1})
    assert outcome == "completed"
    assert driver.pulses == [(17, p) for p in [1500, *NOD_WIDTHS]]
    assert result["position"] == REFERENCE


@pytest.mark.parametrize("patch", [{"repeats": value} for value in (True, 0, 3, -1, 1.0, "2")]
                         + [{"gesture": "tease"}, {"gesture": []}, {"pulse": 1500}])
def test_invalid_gesture_rejected_by_wire_and_planner_before_pulses(mount, patch):
    controller, driver = mount
    args = {**NOD_TWICE, **patch}
    with pytest.raises(ValueError):
        validate_gesture(args)
    with pytest.raises(ValueError):
        Request.parse({"version": 1, "operation_id": uuid.uuid4().hex, "operation": "servo.gesture",
                       "deadline": time.time() + 10, "arguments": args})
    with pytest.raises(ValueError):
        gesture(controller, args)
    assert not driver.pulses and driver.off_count == 0


def test_unknown_or_legacy_reference_fails_closed(mount):
    controller, driver = mount
    rebooted = ServoController(controller.directory, driver=driver, boot_id="other-boot")
    with pytest.raises(ValueError, match="unknown"):
        gesture(rebooted)
    with sqlite3.connect(controller.directory / "servo.sqlite") as db:
        value = json.loads(db.execute("SELECT value FROM state WHERE id=1").fetchone()[0])
        value.pop("reference")
        db.execute("UPDATE state SET value=? WHERE id=1", (json.dumps(value),))
    with pytest.raises(ValueError, match="supervised starting reference"):
        gesture(controller)
    assert not driver.pulses


def test_full_path_and_duration_are_validated_before_first_pulse(mount):
    controller, driver = mount
    path = controller.directory / "servo-config.json"
    config = copy.deepcopy(EXAMPLE_CONFIG)
    # First excursion fits, but the later excursion below the midpoint does not.
    config["axes"]["tilt"]["minimum"] = 1495
    path.write_text(json.dumps(config))
    controller.reference(REFERENCE, supervised=True)
    with pytest.raises(ValueError, match="intermediate"):
        gesture(controller)
    config = copy.deepcopy(EXAMPLE_CONFIG)
    config["max_duration"] = 1.5
    path.write_text(json.dumps(config))
    controller.reference(REFERENCE, supervised=True)
    with pytest.raises(ValueError, match="duration"):
        gesture(controller)
    assert not driver.pulses and not driver.off_count


def test_cancellation_confirms_full_repeats_and_does_not_return(mount):
    controller, driver = mount
    outcome, result = gesture(controller, cancelled=lambda: len(driver.pulses) >= 11)
    assert outcome == "cancelled"
    assert result["completed_repeats"] == 1
    assert result["completed_steps"] == 11
    assert result["position"] == {"pan": 1500, "tilt": 1510}
    assert driver.pulses == [(22, p) for p in [*NOD_WIDTHS, 1510]]
    assert result["pwm_off_confirmed"] and driver.off_count == 1


def test_move_and_gesture_share_lock_and_replay_ledger(mount):
    controller, driver = mount
    with controller.locked():
        with pytest.raises(ValueError, match="busy"):
            gesture(controller)
    operation_id = uuid.uuid4().hex
    gesture(controller, operation_id=operation_id)
    with pytest.raises(ValueError, match="replay"):
        controller.run(operation_id, MOVE, lambda: False)
    assert len(driver.pulses) == 20


def test_disconnect_marks_position_unknown_and_never_returns_to_center(mount):
    controller, driver = mount
    outcome, result = gesture(controller, disconnected=lambda: len(driver.pulses) >= 1)
    assert outcome != "completed"
    assert result["completed_repeats"] == 0 and not result["position_known"]
    assert driver.pulses == [(22, 1510)] and driver.off_count == 1
    with pytest.raises(ValueError, match="unknown"):
        gesture(controller)


def test_preview_selects_correct_tool_and_does_not_guess_target(tmp_path):
    fleet = ServoSimulationFleet(tmp_path / "jobs.sqlite", tmp_path / "mount")
    try:
        model = DeviceFixtureModel(fleet)
        assert model.propose(TEXT).arguments == {"device_id": "raspfan", **NOD_TWICE}
        assert model.propose("RaspFan nod two times").name == "servo.gesture"
        assert model.propose("Nod twice").name == "user.ask"
        assert model.propose("RaspFan or Nova, nod twice").name == "user.ask"
        assert model.propose("RaspFan, left one step").name == "servo.move"
        assert model.propose("RaspFan, turn a little left").arguments == {"device_id": "raspfan", "moves": MOVE}
        assert model.propose("Take a photo with RaspFan").name == "device.image"
        for invalid in ("RaspFan, nod three times", "RaspFan, tease", "RaspFan, do not nod", "Nova, shake"):
            assert not hasattr(model.propose(invalid), "name")
        tools = asyncio.run(RaspFanServer(fleet, lambda: "session").list_tools())
        tool = [tool for tool in tools if tool.name == "servo.gesture"]
        assert len(tool) == 1
        assert tool[0].inputSchema["required"] == ["device_id", "gesture", "repeats"]
    finally:
        fleet.close()


@pytest.mark.parametrize("mode", ["typed", "voice", "deny", "gesture", "count", "target"])
def test_chat_exact_approval_and_persisted_gesture(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ODESSY_RUNTIME_ENGINE", "legacy")
    monkeypatch.setenv("ODESSY_DEPLOYMENT", "single")
    original = DeviceFixtureModel.propose
    requests = []

    def capture(self, *args, **kwargs):
        request = original(self, *args, **kwargs)
        requests.append(request)
        return request

    monkeypatch.setattr(DeviceFixtureModel, "propose", capture)

    class Audio:
        async def start(self): pass
        async def finish(self): return TEXT
        async def speak(self, text): pass
        async def cancel(self): pass
        async def close(self): pass

    async def scenario():
        fleet = ServoSimulationFleet(tmp_path / "jobs.sqlite", tmp_path / "mount")
        voice = DesktopVoice(Audio, host="fixture microphone")
        app = create_preview_app(tmp_path, "test", fleet=fleet, desktop_voice=voice)
        try:
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                             headers={"Authorization": "Bearer test"}) as client:
                    sid = (await client.post("/v1/sessions")).json()["id"]
                    route = "/v1/sessions/" + sid
                    if mode == "voice":
                        record = (await client.post(route + "/voice", json={"action": "start_capture"})).json()
                        response = await client.post(route + "/voice", json={
                            "action": "finish_capture", "capture_id": record["capture_id"]})
                    else:
                        response = await client.post(route + "/turns", json={"text": TEXT})
                    assert response.is_success, response.text
                    for _ in range(500):
                        pending = app.state.sessions[sid].interactions.pending
                        if pending:
                            break
                        await asyncio.sleep(.01)
                    assert len(pending) == 1
                    plan = pending[0]
                    assert plan["kind"] == "approval" and plan["operation"] == "servo.gesture"
                    assert plan["arguments"] == {"device_id": "raspfan", **NOD_TWICE}
                    assert "RaspFan · Nod × 2" in plan["authoritative_prompt"]
                    assert plan["target_identity"]["session_id"] == sid
                    assert not fleet.connection.sent
                    if mode == "count":
                        requests[-1].arguments["repeats"] = 1
                    elif mode == "gesture":
                        requests[-1].arguments["gesture"] = "shake"
                    elif mode == "target":
                        fleet.connection.connection_id = "changed"
                    approval = await client.post(route + "/approvals/" + plan["id"], json={"approved": mode != "deny"})
                    assert approval.is_success, approval.text
                    await asyncio.gather(*tuple(app.state.turn_tasks.values()))
                    if mode not in {"typed", "voice"}:
                        assert not fleet.connection.sent and not fleet.driver.pulses
                        return
                    assert fleet.connection.sent[0]["arguments"] == NOD_TWICE
                    assert len(fleet.connection.sent) == 1
                    assert fleet.driver.pulses == [(22, p) for p in NOD_WIDTHS * 2]
                    snapshot = (await client.get(route)).json()
                    assert "Confirmed 2 of 2 repeats" in snapshot["history"][-1]["assistant"]
                    if mode == "voice":
                        assert any(e["type"] == "voice_transcript" and e["data"]["text"] == TEXT for e in snapshot["events"])
                    await client.delete(route)
                    cid = snapshot["conversation_id"]
                    previous = (await client.get("/v1/conversations/" + cid)).json()
                    resume = await client.post("/v1/conversations/" + cid + "/resume",
                                               json={"expected_revision": previous["revision"]})
                    assert resume.is_success, resume.text
                    jobs = (await client.get("/v1/conversations/" + cid + "/device-jobs")).json()["jobs"]
                    assert len(jobs) == 1 and jobs[0]["result"]["completed_repeats"] == 2
                    assert len(fleet.connection.sent) == 1
        finally:
            await voice.close()
            fleet.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("event", ["job-cancel", "chat-stop", "disconnect"])
def test_gesture_adapter_reuses_cancel_and_unconfirmed_transport(tmp_path, event):
    async def scenario():
        fleet = ServoSimulationFleet(tmp_path / "jobs.sqlite", tmp_path / "mount")
        loop = asyncio.get_running_loop()
        first_pulse = asyncio.Event()
        release_first_step = threading.Event()
        original_set = fleet.driver.set

        def set_pulse(pin, width):
            original_set(pin, width)
            loop.call_soon_threadsafe(first_pulse.set)

        fleet.driver.set = set_pulse

        def hold_first_step(_seconds):
            # Keep the first repeat in flight until the real cancel reaches the client.
            assert release_first_step.wait(5), "servo cancellation was not delivered"

        class HoldUntilCancelled(SimulatedServoClient):
            def cancel(self, operation_id):
                super().cancel(operation_id)
                release_first_step.set()

        class DropAfterPulse(SimulatedServoClient):
            async def receive(self, timeout):
                await asyncio.wait_for(first_pulse.wait(), 5)
                raise ConnectionError("SSH dropped after sending")

        task = None
        try:
            if event == "disconnect":
                fleet.client_factory = DropAfterPulse
            else:
                fleet.client_factory = HoldUntilCancelled
                fleet.connection.controller.sleep = hold_first_step
            server = RaspFanServer(fleet, lambda: "session")
            task = asyncio.create_task(server.call_tool("servo.gesture", {"device_id": "raspfan", **NOD_TWICE},
                                                        before_dispatch=lambda: None))
            if event != "disconnect":
                await asyncio.wait_for(first_pulse.wait(), 5)
            if event == "job-cancel":
                fleet.service.cancel("session", fleet.jobs[-1].id)
            elif event == "chat-stop":
                task.cancel()
            if event == "chat-stop":
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                await task
            job = fleet.jobs[-1]
            assert len(fleet.connection.sent) == 1 and 0 < len(fleet.driver.pulses) < 20
            if event == "disconnect":
                assert job.state == "unconfirmed" and job.result is None
                with pytest.raises(ValueError, match="unknown"):
                    gesture(fleet.connection.controller)
            else:
                assert job.state == "cancelled"
                assert job.result["requested_gesture"] == NOD_TWICE
                assert job.result["completed_repeats"] == 0 and job.result["pwm_off_confirmed"]
        finally:
            release_first_step.set()
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            fleet.close()

    asyncio.run(scenario())


def _base_servo_config() -> dict:
    return {
        "revision": "rev-1",
        "step_seconds": 0.1,
        "max_duration": 5.0,
        "axes": {
            "pan": {"pin": 17, "minimum": 1000, "maximum": 2000, "step_us": 20, "positive_direction": "right"},
            "tilt": {"pin": 22, "minimum": 1000, "maximum": 2000, "step_us": 20, "positive_direction": "up"},
        },
    }


@pytest.mark.parametrize("bad_axes", [["pan", "tilt"], None, 123])
def test_validate_config_rejects_non_dict_axes_with_value_error(bad_axes) -> None:
    cfg = _base_servo_config()
    cfg["axes"] = bad_axes
    with pytest.raises(ValueError, match="Both axes must be calibrated"):
        validate_config(cfg)


@pytest.mark.parametrize(
    "bad_item",
    [
        ["pin", "minimum", "maximum", "step_us", "positive_direction"],
        None,
        42,
    ],
)
def test_validate_config_rejects_non_dict_axis_entry_with_value_error(bad_item) -> None:
    cfg = _base_servo_config()
    cfg["axes"]["pan"] = bad_item
    with pytest.raises(ValueError, match="Invalid axis calibration"):
        validate_config(cfg)
