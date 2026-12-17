from __future__ import annotations

import json
import socket
import threading
from typing import Any

import pytest

from odessy.runtime_backends.harness.bridge import BridgeError, LiveBridge


def _serve_once(greeting: dict[str, Any], *, received: list[str] | None = None, recv_size: int = 4096):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    stop = threading.Event()

    def _run() -> None:
        try:
            server.settimeout(5.0)
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5.0)
                conn.recv(4096)
                conn.sendall((json.dumps(greeting) + "\n").encode("utf-8"))
                if received is not None:
                    while not stop.is_set():
                        conn.settimeout(0.2)
                        try:
                            data = conn.recv(recv_size)
                        except socket.timeout:
                            continue
                        if not data:
                            break
                        received.append(data.decode("utf-8", errors="replace"))
        finally:
            server.close()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return port, stop, thread


@pytest.mark.parametrize("bad_port", [True, False, "8080", None, 0, 70000])
def test_live_bridge_rejects_invalid_port_as_bridge_error(bad_port) -> None:
    with pytest.raises(BridgeError, match="valid port"):
        LiveBridge(bad_port, "secret-token")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_protocol", [True, "v1", [], 2, None])
def test_live_bridge_rejects_invalid_protocol_in_greeting(bad_protocol) -> None:
    port, stop, thread = _serve_once({"type": "hello", "protocol": bad_protocol})
    try:
        with pytest.raises(BridgeError, match="protocol"):
            LiveBridge(port, "secret-token")
    finally:
        stop.set()
        thread.join(timeout=2.0)


@pytest.mark.parametrize("bad_features", ["tools", 123, {"tools": True}])
def test_live_bridge_ignores_non_list_features_without_leaking_threads(bad_features) -> None:
    port, stop, thread = _serve_once({"type": "hello", "protocol": 1, "features": bad_features})
    bridge = LiveBridge(port, "secret-token")
    try:
        assert bridge.features == ()
    finally:
        bridge.close()
        stop.set()
        thread.join(timeout=2.0)


@pytest.mark.parametrize("recv_size", [4096, 1])
def test_live_bridge_writer_survives_unserializable_message(recv_size) -> None:
    received: list[str] = []
    port, stop, thread = _serve_once({"type": "hello", "protocol": 1, "features": []}, received=received, recv_size=recv_size)
    bridge = LiveBridge(port, "secret-token")
    try:
        assert bridge.send({"bad": object()}) is True
        assert bridge.send({"type": "ping", "ok": True}) is True
        deadline = threading.Event()
        for _ in range(50):
            if '"ping"' in "".join(received):
                break
            deadline.wait(0.05)
        assert bridge.dropped_sends == 1
        assert '"ping"' in "".join(received)
    finally:
        bridge.close()
        stop.set()
        thread.join(timeout=2.0)

@pytest.mark.parametrize("protocol", ["PRIVATE_DOCUMENT_MARKER", {"document": "PRIVATE_DOCUMENT_MARKER"}, ["PRIVATE_DOCUMENT_MARKER"]])
def test_handshake_protocol_error_excludes_untrusted_payload(protocol):
    port, stop, thread = _serve_once({"type": "hello", "protocol": protocol})
    try:
        with pytest.raises(BridgeError, match="protocol") as caught:
            LiveBridge(port, "synthetic-token")
        assert "PRIVATE_DOCUMENT_MARKER" not in str(caught.value)
    finally:
        stop.set()
        thread.join(timeout=2.0)


def test_unexpected_greeting_error_excludes_untrusted_payload():
    port, stop, thread = _serve_once({"type": "unexpected", "document": "PRIVATE_DOCUMENT_MARKER"})
    try:
        with pytest.raises(BridgeError, match="greet") as caught:
            LiveBridge(port, "synthetic-token")
        assert "PRIVATE_DOCUMENT_MARKER" not in str(caught.value)
    finally:
        stop.set()
        thread.join(timeout=2.0)
