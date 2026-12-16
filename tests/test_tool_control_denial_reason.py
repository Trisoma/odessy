"""Regression test for preserving denial reasons in ToolControl.handle."""
from __future__ import annotations

import asyncio

from odessy.authority.tool_control import ToolClient, ToolControl


def test_consent_preserves_denial_reason_when_turn_is_still_active() -> None:
    async def run() -> None:
        async def deny(_details):
            return False, 'user denied high-risk action'

        control = ToolControl(asyncio.get_running_loop(), deny)
        client = ToolClient(*control.address)
        try:
            control.begin()
            approved, reason = await asyncio.to_thread(client.consent, {'operation': 'write'})
            assert approved is False
            assert reason == 'user denied high-risk action'
        finally:
            control.close()

    asyncio.run(run())
