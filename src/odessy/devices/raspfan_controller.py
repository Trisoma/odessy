"""RaspFan controller v1. Run this file with system Python on the Pi."""
from __future__ import annotations

import base64
import json
import math
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

VERSION = 1
MAX_REQUEST = 4096
MAX_IMAGE = 256 * 1024
SERVO_OPERATIONS = frozenset(("servo.move", "servo.gesture"))
OPERATIONS = frozenset(("device.status", "camera.capture", "controller.capabilities")) | SERVO_OPERATIONS


@dataclass(frozen=True)
class Request:
    version: int
    operation_id: str
    operation: str
    deadline: float
    arguments: dict

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("Invalid controller request")
        request = cls(**value)
        if (type(request.version) is not int or request.version != VERSION
                or not isinstance(request.operation_id, str)
                or not re.fullmatch(r"[a-f0-9]{32}", request.operation_id)
                or not isinstance(request.operation, str) or request.operation not in OPERATIONS
                or not isinstance(request.arguments, dict)
                or type(request.deadline) not in (int, float)
                or not math.isfinite(request.deadline)
                or not time.time() < request.deadline <= time.time() + 60):
            raise ValueError("Unsupported, expired or invalid controller request")
        if request.operation == "servo.move":
            try:
                from .servo_plan import validate_moves
            except ImportError:
                from servo_plan import validate_moves
            if set(request.arguments) != {"moves"}:
                raise ValueError("Only an ordered sequence is accepted")
            validate_moves(request.arguments["moves"])
        elif request.operation == "servo.gesture":
            try:
                from .servo_plan import validate_gesture
            except ImportError:
                from servo_plan import validate_gesture
            validate_gesture(request.arguments)
        elif request.arguments != {}:
            raise ValueError("This operation accepts no arguments")
        return request


@dataclass(frozen=True)
class Response:
    version: int
    operation_id: str
    operation: str
    outcome: str
    result: dict
    image_b64: str | None

    @classmethod
    def parse(cls, value, *, operation_id, operation):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("Invalid controller response")
        response = cls(**value)
        if (type(response.version) is not int or response.version != VERSION
                or response.operation_id != operation_id or response.operation != operation
                or response.outcome not in ("completed", "failed", "cancelled")
                or not isinstance(response.result, dict)
                or (response.image_b64 is not None and not isinstance(response.image_b64, str))):
            raise ValueError("Controller response does not match the original operation")
        return response


def camera_binary():
    return shutil.which("rpicam-still") or shutil.which("libcamera-still")


def motion_ready(directory, remaining):
    import hashlib
    import sqlite3
    try:
        from .servo_plan import validate_config, _plan_directions
    except ImportError:
        from servo_plan import validate_config, _plan_directions
    try:
        config = validate_config(json.loads((directory / 'servo-config.json').read_text(encoding='utf-8')))
        digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        boot = Path('/proc/sys/kernel/random/boot_id').read_text(encoding='utf-8').strip()
        db = sqlite3.connect((directory / 'servo.sqlite').as_uri() + '?mode=ro', uri=True, timeout=.25)
        try:
            row = db.execute('SELECT value FROM state WHERE id=1').fetchone()
        finally:
            db.close()
        state = json.loads(row[0]) if row is not None else {}
        if not state.get('known') or state.get('boot') != boot or state.get('config') != digest:
            return False
        _plan_directions(config, state['position'], [])
        _plan_directions(config, state['reference'], [])
        result = subprocess.run(['pigs', 'pigpv'], capture_output=True, timeout=min(remaining, 1), check=False)
        return result.returncode == 0 and result.stdout.strip().isdigit()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, subprocess.SubprocessError):
        return False


def execute(request):
    remaining = request.deadline - time.time()
    if remaining <= 0:
        raise ValueError("Controller deadline expired; nothing captured")
    binary = camera_binary()
    if request.operation in ("device.status", "controller.capabilities"):
        listing = subprocess.run([binary, "--list-cameras"], capture_output=True,
                                 timeout=min(remaining, 5), check=False) if binary else None
        available = bool(listing and listing.returncode == 0
                         and re.search(rb"(?m)^\s*0\s*:", listing.stdout + listing.stderr))
        if request.operation == "controller.capabilities":
            remaining = request.deadline - time.time()
            return {"status": True, "photo": available, "motion": remaining > 0 and
                    motion_ready(Path(__file__).resolve().parent, remaining)}, None
        return {"hostname": socket.gethostname(), "camera_available": available,
                "camera": "ov5647" if listing and b"ov5647" in listing.stdout + listing.stderr else None,
                "simulated": False}, None
    if not binary:
        raise ValueError("Camera program unavailable")
    # Fixed dimensions keep even a poorly compressed RGB PNG within the store limit.
    with tempfile.TemporaryDirectory(prefix="odessy-capture-") as directory:
        output = Path(directory) / "still.png"
        completed = subprocess.run([binary, "--nopreview", "--immediate", "--timeout", "1000",
            "--width", "320", "--height", "240", "--encoding", "png", "--output", str(output)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=min(remaining, 15), check=False)
        if completed.returncode or not output.is_file():
            raise ValueError("Camera did not return a still image")
        with output.open("rb") as stream:
            image = stream.read(MAX_IMAGE + 1)
        if not 0 < len(image) <= MAX_IMAGE or image[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Camera returned an invalid or oversized PNG")
        return {"hostname": socket.gethostname(), "simulated": False}, image


def main():
    # The ready message proves login and controller startup before Odessy dispatches.
    if len(sys.argv) > 1:
        from servo_controller import reference_cli
        return reference_cli(sys.argv[1:], Path(__file__).resolve().parent)
    print(json.dumps({"ready": VERSION}), flush=True)
    raw = bytearray()
    # Avoid prefetching a later cancellation into Python's buffered stdin.
    while len(raw) <= MAX_REQUEST:
        byte = sys.stdin.buffer.raw.read(1)
        if not byte:
            break
        raw.extend(byte)
        if byte == b"\n":
            break
    raw = bytes(raw)
    request = None
    try:
        if not raw.endswith(b"\n") or len(raw) > MAX_REQUEST:
            raise ValueError("Controller request exceeds byte limit")
        request = Request.parse(json.loads(raw))
        outcome = "completed"
        if request.operation in SERVO_OPERATIONS:
            try:
                from .servo_controller import ServoController, InputControl
            except ImportError:
                from servo_controller import ServoController, InputControl
            control = InputControl(sys.stdin.buffer, request.operation_id)
            controller = ServoController(Path(__file__).resolve().parent)
            if request.operation == "servo.gesture":
                outcome, result = controller.gesture(request.operation_id, request.arguments,
                    control.cancelled, control.disconnected, request.deadline)
            else:
                outcome, result = controller.run(request.operation_id, request.arguments["moves"],
                    control.cancelled, control.disconnected, request.deadline)
            image = None
        else:
            result, image = execute(request)
        response = Response(VERSION, request.operation_id, request.operation, outcome, result,
                            base64.b64encode(image).decode("ascii") if image else None)
    except (ValueError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
        if request is None:
            return 2
        response = Response(VERSION, request.operation_id, request.operation, "failed",
                            {"error": "Controller could not complete the operation"}, None)
    print(json.dumps(asdict(response), allow_nan=False, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
