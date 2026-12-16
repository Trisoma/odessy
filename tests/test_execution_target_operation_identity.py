from __future__ import annotations

from odessy.runtime.execution_target import ExecutionTargetResolver


class _Action:
    def __init__(self, name: str, **arguments: object) -> None:
        self.name = name
        self.arguments = arguments


class _OperationOnlyServer:
    def operation_identity(self, name: str, arguments: dict[str, object]) -> dict[str, object]:
        return {"device_id": arguments["device_id"], "operation": name}


class _ExecutionOnlyServer:
    def execution_identity(self, arguments: dict[str, object]) -> dict[str, object]:
        return {"host": arguments["host"]}


def test_operation_identity_is_called_without_execution_identity() -> None:
    server = _OperationOnlyServer()
    resolver = ExecutionTargetResolver((server,))
    action = _Action("servo.gesture", device_id="pi-cam", gesture="nod", repeats=1)

    target = resolver.identity(action, {"servo.gesture": (None, server)})

    assert target["device_id"] == "pi-cam"
    assert target["operation"] == "servo.gesture"


def test_execution_identity_still_used_when_operation_identity_absent() -> None:
    server = _ExecutionOnlyServer()
    resolver = ExecutionTargetResolver((server,))
    action = _Action("ssh.run", host="build-box", command="uname -a")

    target = resolver.identity(action, {"ssh.run": (None, server)})

    assert target["host"] == "build-box"
