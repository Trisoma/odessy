"""Regression tests for InteractionBroker question quota and choice normalization."""
from __future__ import annotations

import asyncio

from odessy.interaction.broker import InteractionBroker


def test_ask_does_not_burn_question_quota_when_busy():
    async def run():
        broker = InteractionBroker(
            lambda *args: None,
            lambda value: value,
            {'max_questions': 1},
        )
        broker.start_turn('turn-1')

        # Occupy the turn with a pending approval so ask() returns 'busy'.
        approval_task = asyncio.create_task(broker.request_approval({'risk': 'medium'}))
        await asyncio.sleep(0)
        busy_result = await broker.ask('Which environment?')
        assert busy_result['status'] == 'busy'

        # Resolve the approval; the turn's single question quota must still be available.
        approval_id = broker.pending_approvals[0]['id']
        broker.resolve_approval(approval_id, True, channel='authenticated_ui')
        assert await approval_task is True

        question_task = asyncio.create_task(broker.ask('Which environment?'))
        await asyncio.sleep(0)
        qid = broker.pending_questions[0]['id']
        broker.resolve_question(qid, 'staging', channel='authenticated_ui')
        result = await question_task
        assert result['status'] == 'ok'
        assert result['answer'] == 'staging'

    asyncio.run(run())


def test_ask_normalizes_choice_whitespace_so_resolve_question_matches():
    async def run():
        broker = InteractionBroker(lambda *args: None, lambda value: value)
        broker.start_turn('turn-1')

        task = asyncio.create_task(
            broker.ask('Pick one', choices=['  staging  ', 'prod'], allow_free_text=False)
        )
        await asyncio.sleep(0)
        qid = broker.pending_questions[0]['id']
        broker.resolve_question(qid, 'staging', channel='authenticated_ui')
        result = await task
        assert result['status'] == 'ok'
        assert result['answer'] == 'staging'

    asyncio.run(run())
