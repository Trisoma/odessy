from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from odessy.monitoring.api import register


class _FakeMonitor:
    def __init__(self, responses: dict[str, object], ssh_host_id: str = "host_ssh_1", ssh_alias: str = "devbox"):
        self._responses = responses
        self.settings = SimpleNamespace(
            ssh_selected_id=ssh_host_id,
            ssh_targets=(),
            ssh_host_id=ssh_host_id,
            ssh_alias=ssh_alias,
        )

    async def request(self, method: str, path: str, query=None):
        return self._responses[path]


def _client(responses: dict[str, object]) -> TestClient:
    app = FastAPI()
    register(app, _FakeMonitor(responses))
    return TestClient(app)


def test_hosts_endpoint_handles_null_generation_non_dict_trust_and_null_hosts() -> None:
    client = _client(
        {
            "/internal/v1/hosts": {
                "hosts": [
                    {
                        "host_id": "host_ssh_1",
                        "trust": "ssh",
                        "generation": None,
                        "connectivity": "online",
                    },
                    {
                        "host_id": "host_bad_trust",
                        "trust": ["unexpected"],
                        "connectivity": "offline",
                    },
                ]
            }
        }
    )
    resp = client.get("/v1/monitoring/hosts")
    assert resp.status_code == 200
    hosts = resp.json()["hosts"]
    assert hosts[0]["trust"] == {"state": "unknown", "local_revision": None}
    assert hosts[0]["connection"] == {"method": "ssh", "alias": "devbox"}
    assert hosts[1]["connection"] == {"method": "unknown"}

    null_hosts_client = _client({"/internal/v1/hosts": {"hosts": None}})
    null_resp = null_hosts_client.get("/v1/monitoring/hosts")
    assert null_resp.status_code == 200
    assert null_resp.json()["hosts"] == []


def test_ssh_computer_handles_null_host_and_non_dict_nested_fields() -> None:
    client = _client(
        {
            "/internal/v1/hosts/host_ssh_1": {
                "host": None,
            }
        }
    )
    resp = client.get("/v1/ssh/computer")
    assert resp.status_code == 200
    computer = resp.json()["computer"]
    assert computer["host_id"] == "host_ssh_1"
    assert computer["readiness"] == "unavailable"
    assert computer["status"]["connectivity"] == "unknown"
    assert computer["status"]["observed_at"] is None
    assert computer["status"]["latency_ms"] is None

    malformed_nested = _client(
        {
            "/internal/v1/hosts/host_ssh_1": {
                "host": {
                    "host_id": "host_ssh_1",
                    "connectivity": ["bad"],
                    "sample": "bad",
                    "fingerprint_sha256": "abc123",
                }
            }
        }
    )
    resp2 = malformed_nested.get("/v1/ssh/computer")
    assert resp2.status_code == 200
    computer2 = resp2.json()["computer"]
    assert computer2["readiness"] == "unavailable"
    assert computer2["status"]["connectivity"] == "unknown"
    assert computer2["status"]["observed_at"] is None
    assert computer2["status"]["latency_ms"] is None
