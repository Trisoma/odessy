from __future__ import annotations

import pytest

from odessy.devices.servo_plan import validate_config


def _base_config() -> dict:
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
    cfg = _base_config()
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
    cfg = _base_config()
    cfg["axes"]["pan"] = bad_item
    with pytest.raises(ValueError, match="Invalid axis calibration"):
        validate_config(cfg)
