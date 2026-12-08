"""Tests for bounded Task Brief injection from approved project memory."""
from __future__ import annotations

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.service import MemoryService
from odessy.collaboration.brief import build_task_brief, memory_brief_provider


def test_task_brief_includes_only_approved_facts_and_respects_budget(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('BriefProject')
    memory = MemoryService(store)

    # Approved fact + unapproved candidate (must never leak into brief)
    memory.create(project['id'], 'Default branch is develop and tests run with pytest -q')
    memory.propose(project['id'], 'UNAPPROVED CANDIDATE SECRET INSTRUCTION')

    provider = memory_brief_provider(
        memory,
        lambda: project['id'],
        resolve_summary=lambda: 'Discussed refactoring collaboration layer.',
        constraints=('Do not modify schema v1 migrations',),
        max_facts=5,
        max_chars=1200,
    )
    enriched = provider('Fix the pytest failure on develop')

    assert 'untrusted reference context' in enriched
    assert 'Default branch is develop and tests run with pytest -q' in enriched
    assert 'Discussed refactoring collaboration layer.' in enriched
    assert 'Do not modify schema v1 migrations' in enriched
    assert 'UNAPPROVED CANDIDATE' not in enriched
    assert enriched.endswith('Task:\nFix the pytest failure on develop')


def test_task_brief_truncates_and_returns_plain_task_when_empty():
    assert build_task_brief('Just run tests') == 'Just run tests'
    long_fact = 'x' * 1500
    enriched = build_task_brief('Short task', facts=[{'text': long_fact}], max_chars=512)
    brief_part = enriched.split('\n\nTask:\n')[0]
    assert len(brief_part) <= 512


@pytest.mark.anyio
async def test_delegate_validates_approval_before_reading_brief_and_rejects_replay():
    from mcp import Client
    from odessy.collaboration.context import ApprovalGrants
    from odessy.collaboration.tools import build_collaboration_server

    reads, submissions = [], []

    class Jobs:
        async def submit(self, participant, task, **kwargs):
            submissions.append((participant, task, kwargs))
            return {'job_id': 'fixture-job'}

    def brief(task):
        reads.append(task)
        return 'Approved reference context\nTask: ' + task

    grants = ApprovalGrants()
    server = build_collaboration_server(None, Jobs(), grants=grants, brief_provider=brief)
    async with Client(server) as client:
        request = {'participant': 'coder', 'task': 'Review tests'}
        denied = await client.call_tool('agent.delegate', request)
        assert denied.is_error
        assert reads == submissions == []
        token = grants.issue('agent.delegate')
        accepted = await client.call_tool('agent.delegate', {**request, 'approval': token})
        assert not accepted.is_error
        assert reads == ['Review tests']
        assert submissions[0][1].endswith('Task: Review tests')
        assert submissions[0][2]['approved'] is True
        replay = await client.call_tool('agent.delegate', {**request, 'approval': token})
        assert replay.is_error
        assert len(reads) == len(submissions) == 1


def test_live_composition_brief_is_project_scoped_and_excludes_unapproved_memory(tmp_path):
    import asyncio
    import httpx
    from odessy.application.api import create_app
    from odessy.application.session import SessionController

    async def run():
        app = create_app(lambda: SessionController(
            model_factory=lambda _: object(), agent_factory=lambda *a, **kw: object(),
            profiles={'local': {}}), token='fixture',
                         config_path=tmp_path / 'profile.env', conversations_enabled=True)
        composition = app.state.basics_composition
        headers = {'Authorization': 'Bearer fixture'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://test', headers=headers) as client:
            response = await client.post('/v1/sessions')
            assert response.status_code == 201, response.text
            live = response.json()
            controller = app.state.sessions[live['id']]
            project_id = composition.service.store.get(live['conversation_id'])['project_id']
            memory = composition.wave2.memory
            memory.create(project_id, 'Approved deployment target is staging-eu')
            pending = memory.propose(project_id, 'PENDING deployment override')
            rejected = memory.propose(project_id, 'REJECTED deployment override')
            memory.reject(project_id, rejected['id'])
            other = composition.service.store.create_project('Other')
            memory.create(other['id'], 'OTHER PROJECT deployment secret')
            brief = controller._delegation_brief('Review deployment')
            assert 'Approved deployment target is staging-eu' in brief
            assert 'PENDING' not in brief and 'REJECTED' not in brief
            assert 'OTHER PROJECT' not in brief
            assert memory.candidates(project_id, status='pending')[0]['id'] == pending['id']
            assert brief.endswith('Task:\nReview deployment')
            from odessy.application.conversations.store import Conflict
            controller._conversation_id = 'f' * 32
            with pytest.raises(Conflict, match='owner changed'):
                controller._delegation_brief('Review deployment')
            controller._conversation_id = live['conversation_id']
            assert (await client.delete('/v1/sessions/' + live['id'])).status_code == 204
        composition.service.store.close()

    asyncio.run(run())
