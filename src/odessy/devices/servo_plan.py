"""Ordered servo planning shared by the adapter and standalone Pi controller."""
from __future__ import annotations

DIRECTIONS = ("left", "right", "up", "down")
MAX_MOVES = 12
MAX_STEPS = 20
MAX_TOTAL_STEPS = 40


def validate_moves(moves):
    if not isinstance(moves, list) or not 1 <= len(moves) <= MAX_MOVES:
        raise ValueError("Provide one to twelve ordered moves")
    result = []
    for move in moves:
        if (not isinstance(move, dict) or set(move) != {"direction", "steps"}
                or move["direction"] not in DIRECTIONS
                or type(move["steps"]) is not int or not 1 <= move["steps"] <= MAX_STEPS):
            raise ValueError("Each move needs a valid direction and one to twenty integer steps")
        result.append(dict(move))
    if sum(move["steps"] for move in result) > MAX_TOTAL_STEPS:
        raise ValueError("Sequence exceeds forty steps")
    return result


def expand_moves(moves):
    return [move["direction"] for move in validate_moves(moves) for _ in range(move["steps"])]


def sequence_label(moves):
    return ", then ".join(f'{move["direction"]} × {move["steps"]}' for move in validate_moves(moves)).capitalize()


def validate_config(config):
    if not isinstance(config, dict) or set(config) != {"revision", "axes", "step_seconds", "max_duration"}:
        raise ValueError("Invalid servo configuration")
    if not isinstance(config["revision"], str) or not config["revision"]:
        raise ValueError("Calibration revision is required")
    if (type(config["step_seconds"]) not in (int, float) or not .05 <= config["step_seconds"] <= .5
            or type(config["max_duration"]) not in (int, float) or not .1 <= config["max_duration"] <= 20):
        raise ValueError("Invalid movement duration limits")
    if set(config["axes"]) != {"pan", "tilt"}:
        raise ValueError("Both axes must be calibrated")
    for axis, pin, directions in (("pan", 17, ("left", "right")), ("tilt", 22, ("up", "down"))):
        item = config["axes"][axis]
        if (set(item) != {"pin", "minimum", "maximum", "step_us", "positive_direction"}
                or any(type(item[k]) is not int for k in ("pin", "minimum", "maximum", "step_us"))
                or item["pin"] != pin or not 500 <= item["minimum"] < item["maximum"] <= 2500
                or not 1 <= item["step_us"] <= 50 or item["positive_direction"] not in directions):
            raise ValueError("Invalid axis calibration")
    return config


def plan_sequence(config, position, moves):
    config = validate_config(config)
    directions = expand_moves(moves)
    if len(directions) * config["step_seconds"] > config["max_duration"]:
        raise ValueError("Sequence exceeds configured duration")
    if not isinstance(position, dict) or set(position) != {"pan", "tilt"}:
        raise ValueError("A supervised starting reference is required")
    current = dict(position)
    for name, value in current.items():
        axis = config["axes"][name]
        if type(value) is not int or not axis["minimum"] <= value <= axis["maximum"]:
            raise ValueError("Starting reference is outside configured travel")
    plan = []
    for direction in directions:
        name = "pan" if direction in ("left", "right") else "tilt"
        axis = config["axes"][name]
        current[name] += axis["step_us"] * (1 if direction == axis["positive_direction"] else -1)
        if not axis["minimum"] <= current[name] <= axis["maximum"]:
            raise ValueError("An intermediate step exceeds calibrated travel; nothing moved")
        plan.append((direction, name, axis["pin"], current[name]))
    return plan
