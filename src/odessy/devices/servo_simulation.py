"""Explicit local servo fixture; never substitutes for an unavailable real mount."""
from __future__ import annotations

import asyncio
import json
import re
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from odessy.runtime.types import FinalResponse, ToolRequest
from .raspfan import RaspFanFleet
from .raspfan_controller import SERVO_OPERATIONS
from .servo_controller import ServoController
from .servo_plan import validate_moves

_GESTURE_RE = re.compile(r'\b(nod|shake|tease)\b')
_NEGATION_RE = re.compile(r"\b(?:not|never|don't|cancel|stop)\b")
_COURTESY_SUFFIX_RE = re.compile(r'(?:^|\s)(?:for me(?: please)?|please)$')
_NON_GESTURE_RE = re.compile(r'\b(?:photo|image|left|right|up|down)\b')
_SMALL_MOVE_RE = re.compile(r'\b(?:a little|a bit|slightly)\s+(left|right|up|down)\b')

EXAMPLE_CONFIG = {'revision': 'simulation-only', 'step_seconds': .1, 'max_duration': 5,
    'axes': {'pan': {'pin': 17, 'minimum': 1450, 'maximum': 1550, 'step_us': 10, 'positive_direction': 'left'},
             'tilt': {'pin': 22, 'minimum': 1450, 'maximum': 1550, 'step_us': 10, 'positive_direction': 'up'}}}


def servo_request(fleet, text, selected=None):
    words = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
    text_lower = text.lower()
    gesture = _GESTURE_RE.search(text_lower)
    if _NEGATION_RE.search(text_lower):
        return FinalResponse('No motion requested. Nothing ran.')
    if gesture:
        suffix = text_lower[gesture.end():].strip(' .,!?:')
        suffix = _COURTESY_SUFFIX_RE.sub('', suffix).strip(' ,')
        repeats = {'': 1, 'once': 1, 'one time': 1, '1 time': 1, '1': 1,
                   'twice': 2, 'two times': 2, '2 times': 2, '2': 2}.get(suffix)
        if (repeats is None or gesture[1] == 'tease'
                or _NON_GESTURE_RE.search(text_lower)):
            return FinalResponse('Request one nod or shake, once or twice. Nothing ran.')
        operation, payload = 'servo.gesture', {'gesture': gesture[1], 'repeats': repeats}
    else:
        moves = []
        for match in re.finditer(r'\b(left|right|up|down)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b', text.lower()):
            value = match[2]
            moves.append({'direction': match[1], 'steps': int(value) if value.isdigit() else words[value]})
        if not moves:
            small_move = _SMALL_MOVE_RE.search(text_lower)
            if small_move and len(re.findall(r'\b(left|right|up|down)\b', text_lower)) == 1:
                moves = [{'direction': small_move[1], 'steps': 1}]
            else:
                return FinalResponse('Specify an ordered direction and positive number of steps. Nothing ran.')
        try:
            validate_moves(moves)
        except ValueError as error:
            return FinalResponse(str(error) + '. Nothing ran.')
        operation, payload = 'servo.move', {'moves': moves}
    names = [d for d in fleet.devices.values() if any(re.search(r'\b' + re.escape(name.lower()) + r'\b', (selected or text).lower())
              for name in (d.id, d.alias, *d.names))]
    if len(names) != 1:
        return ToolRequest('user.ask', {'question': 'Which device should move?',
            'choices': [d.alias for d in fleet.devices.values()], 'allow_free_text': False})
    if names[0].id != 'raspfan':
        return FinalResponse('Only registered RaspFan supports servo motion. Nothing ran.')
    return ToolRequest(operation, {'device_id': 'raspfan', **payload})


class SimulatedPulseDriver:
    def __init__(self):
        self.pulses = []
        self.off_count = 0

    def set(self, pin, pulse):
        self.pulses.append((pin, pulse))

    def off(self):
        self.off_count += 1


class SimulatedServoClient:
    def __init__(self, connection):
        self.connection = connection
        self.cancelled = threading.Event()
        self.disconnected = threading.Event()
        self.task = None

    def binding(self):
        if self.connection.revoked:
            raise PermissionError('Simulated connection revoked')
        return self.connection.connection_id

    async def open(self, expected):
        if self.binding() != expected:
            raise PermissionError('Simulated identity changed')

    def send(self, request):
        self.request = request
        self.connection.sent.append(request)
        if request['operation'] not in SERVO_OPERATIONS:
            return
        controller = self.connection.controller
        if request['operation'] == 'servo.gesture':
            operation, arguments = controller.gesture, request['arguments']
        else:
            operation, arguments = controller.run, request['arguments']['moves']
        self.task = asyncio.create_task(asyncio.to_thread(operation, request['operation_id'], arguments,
            self.cancelled.is_set, self.disconnected.is_set, request['deadline']))

    def cancel(self, operation_id):
        if operation_id != self.request['operation_id']:
            raise PermissionError('Wrong operation cancellation')
        self.cancelled.set()

    async def receive(self, timeout):
        request = self.request
        if request['operation'] in SERVO_OPERATIONS:
            try:
                outcome, result = await asyncio.wait_for(asyncio.shield(self.task), timeout)
            except ValueError as error:
                outcome, result = 'failed', {'error': str(error)}
            result['simulated'] = True
        else:
            outcome, result = 'completed', {'hostname': 'Simulated RaspFan', 'simulated': True,
                                           'camera_available': False}
        return {'version': 1, 'operation_id': request['operation_id'], 'operation': request['operation'],
                'outcome': outcome, 'result': result, 'image_b64': None}

    async def close(self):
        if self.task is not None and not self.task.done():
            self.disconnected.set()
            await asyncio.wait_for(asyncio.shield(self.task), 3)


class ServoSimulationFleet(RaspFanFleet):
    model_label = 'Servo simulation (no hardware or live model)'

    def __init__(self, database, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        config = directory / 'servo-config.json'
        if not config.exists():
            config.write_text(json.dumps(EXAMPLE_CONFIG), encoding='utf-8')
        self.driver = SimulatedPulseDriver()
        controller = ServoController(directory, driver=self.driver, boot_id='simulation')
        if not (directory / 'servo.sqlite').exists():
            controller.reference({'pan': 1500, 'tilt': 1500}, supervised=True)
        connection = SimpleNamespace(revoked=False, connection_id='servo-simulation',
            fingerprint='SIMULATED:no-host-key', host=SimpleNamespace(hostname='simulation', user='fixture', port=22),
            controller=controller, sent=[])
        super().__init__(database, connection, client_factory=SimulatedServoClient)
        self.devices['raspfan'] = replace(self.devices['raspfan'], simulated=True)
        self.preview_identity = {'simulation': 'raspfan-servo-v1'}
