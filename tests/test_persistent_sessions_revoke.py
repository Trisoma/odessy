"""Regression tests for PersistentSessions.revoke and revoke_all cleanup."""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from odessy.tools.mcp_client import connection_fingerprint
from odessy.tools.persistent_sessions import PersistentSessions


@dataclass
class _FakeConfig:
    name: str = "demo"
    transport: str = "stdio"
    command: tuple[str, ...] = ("echo", "hi")
    args: tuple[str, ...] = ()
    url: str = ""
    timeout: float = 5.0
    env: tuple[str, ...] = ()
    headers: dict[str, str] = field(default_factory=dict)
    protocol_mode: str = "auto"


class _FakeSession:
    def __init__(self, *, fail_close: bool = False) -> None:
        self.closed = False
        self.fail_close = fail_close

    async def close(self) -> None:
        self.closed = True
        if self.fail_close:
            raise RuntimeError("close failed")


@pytest.mark.anyio
async def test_revoke_all_closes_remaining_sessions_when_one_close_fails() -> None:
    owner = PersistentSessions()
    first = _FakeSession(fail_close=True)
    second = _FakeSession(fail_close=False)
    owner._sessions._sessions["s1:fp1:c1"] = first
    owner._sessions._sessions["s2:fp2:c2"] = second

    with pytest.raises(RuntimeError, match="close failed"):
        await owner.revoke_all()

    assert first.closed is True
    assert second.closed is True
    assert owner.active_sessions() == 0


@pytest.mark.anyio
async def test_revoke_clears_lingering_credential_generations() -> None:
    owner = PersistentSessions()
    cfg = _FakeConfig()
    conn_fp = connection_fingerprint(cfg)
    stale = _FakeSession()
    current = _FakeSession()
    other = _FakeSession()
    owner._sessions._sessions[f"{cfg.name}:{conn_fp}:oldcred"] = stale
    owner._sessions._sessions[f"{cfg.name}:{conn_fp}:newcred"] = current
    owner._sessions._sessions["unrelated:otherfp:cred"] = other
    owner._credential_by_key[f"{cfg.name}:{conn_fp}"] = "newcred"

    await owner.revoke(cfg)

    assert stale.closed is True
    assert current.closed is True
    assert other.closed is False
    assert owner.active_sessions() == 1
