from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from odessy.authority import action_approval
from odessy.authority.policy import OdessyPolicy
from odessy.runtime.types import PolicyDecision, ToolRequest


@dataclass(frozen=True)
class _SampleDataclass:
    name: str


def test_plain_rejects_dataclass_type_with_value_error() -> None:
    with pytest.raises(ValueError, match="Unsupported approval identity"):
        action_approval._plain(_SampleDataclass)


def test_build_action_approval_rejects_non_mapping_arguments(tmp_path: Path) -> None:
    policy = OdessyPolicy(tmp_path)
    request = ToolRequest("terminal.run", ["not", "a", "mapping"])  # type: ignore[arg-type]
    decision = PolicyDecision("confirm", "", "medium")

    with pytest.raises(ValueError, match="mapping"):
        action_approval.build_action_approval(
            request, decision, policy, call_id="c1", execution_target="jetson"
        )


@pytest.mark.parametrize(
    ("tool_name", "bad_args"),
    [
        ("servo.move", {}),
        ("servo.move", {"moves": "invalid"}),
        ("servo.gesture", {}),
        ("servo.gesture", {"gesture": None, "repeats": 1}),
        ("servo.gesture", {"gesture": "nod", "repeats": True}),
        ("servo.gesture", {"gesture": "nod"}),
    ],
)
def test_malformed_servo_arguments_raise_value_error_and_fail_matches_cleanly(
    tmp_path: Path, tool_name: str, bad_args: dict[str, object]
) -> None:
    policy = OdessyPolicy(tmp_path)
    decision = PolicyDecision("confirm", "", "medium")

    valid_request = ToolRequest(
        "servo.gesture",
        {"device_id": "pi-1", "gesture": "nod", "repeats": 1},
    )
    plan = action_approval.build_action_approval(
        valid_request, decision, policy, call_id="c1", execution_target="pi-1"
    )

    bad_request = ToolRequest(tool_name, bad_args)
    with pytest.raises(ValueError):
        action_approval.build_action_approval(
            bad_request, decision, policy, call_id="c1", execution_target="pi-1"
        )

    assert not plan.matches(bad_request, decision, policy, execution_target="pi-1")
