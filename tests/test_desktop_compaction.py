"""Desktop compaction through the live turn, settings and manual API entry points."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from odessy.application.api import create_app
from odessy.application.conversations.lifecycle import ConversationRecorder
from odessy.application.conversations.service import ConversationService
from odessy.application.session import SessionController
from odessy.collaboration.config import CollaborationConfig, ParticipantProfile, load_config
from odessy.models.cloud_model import CloudModel

from test_context_semantic import Recorder, setup
from test_context_service import exchange


@pytest.mark.parametrize('mode', ['automatic', 'manual', 'disabled'])
def test_desktop_compaction_uses_selected_model(tmp_path, monkeypatch, mode):
    async def run():
        calls = Recorder()
        provider_done = asyncio.Event()
        loop = asyncio.get_running_loop()

        def complete(adapter, prompt):
            assert adapter is not model
            assert (adapter.provider, adapter.model, adapter.base_url) == (
                'openai', 'chosen-model', 'https://compaction.example.test/v1')
            assert not adapter.conversation_context and adapter.retries == 0
            assert adapter.timeout <= 15 and adapter.openai_max_tokens <= 1536
            loop.call_soon_threadsafe(provider_done.set)
            return calls(prompt)

        monkeypatch.setattr(CloudModel, 'complete_text', complete)
        monkeypatch.setenv('ODESSY_CONTEXT_WINDOW_TOKENS', '400')
        profile = ParticipantProfile('chosen', 'cloud', provider='openai', model='chosen-model',
                                     endpoint='https://compaction.example.test/v1')
        model = CloudModel('openai', profile.model, 'fixture-key', profile.endpoint)
        config = CollaborationConfig(participants={'chosen': profile})
        config_path = tmp_path / 'profiles.toml'
        store, conversation, context = setup(tmp_path)
        cid = conversation['id']
        for index in range(4):
            exchange(store, cid, index, f'older user {index} ' + 'word ' * 70,
                     f'older assistant {index} ' + 'word ' * 70)
        controller = SessionController(model_factory=lambda name: model, agent_factory=lambda *a: None,
                                       profiles={'chosen': profile}, selected_profile='chosen')
        controller._conversation_id = cid
        controller._conversation_recorder = ConversationRecorder(ConversationService(store), cid)
        controller._basics_composition = SimpleNamespace(context_provider=context)

        async def finish_turn(*args, **kwargs):
            controller._conversation_recorder.settle('Last settled reply')
            return 'Last settled reply'

        controller._run_turn_impl = finish_turn
        app = create_app(lambda: controller, config=config, config_path=config_path, token='fixture')
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test',
                                         headers={'Authorization': 'Bearer fixture'}) as client:
                created = await client.post('/v1/sessions')
                assert created.is_success, created.text
                url = f'/v1/sessions/{created.json()["id"]}/compact'
                assert (await client.post(url)).status_code == 409
                settings = '/v1/settings/model-profiles'
                snapshot = (await client.get(settings)).json()
                assert snapshot['profiles'][0]['model_written_compaction'] is False
                update = {'instance_id': snapshot['instance_id'], 'revision': snapshot['revision'],
                          'model': profile.model, 'endpoint': profile.endpoint,
                          'model_written_compaction': True}
                if mode != 'disabled':
                    result = await client.put(settings + '/chosen', json=update)
                    assert result.is_success, result.text
                    assert load_config(config_path).participants['chosen'].model_written_compaction
                if mode in {'disabled', 'automatic'}:
                    await controller.run_turn('Latest user message', context=object())
                    if mode == 'automatic':
                        await asyncio.wait_for(provider_done.wait(), 3)
                if mode == 'disabled':
                    assert (await client.post(url)).status_code == 409
                    assert not calls.prompts
                    assert context.summarize(cid)['method'] == 'extractive-v1'
                    return
                result = await client.post(url)
                assert result.json() == {'method': 'semantic-v1'}, result.text
                assert len(calls.prompts) == 1 and 'older user 0' in calls.prompts[0]
                assert 'older user 3' not in calls.prompts[0]
                assert 'Last settled reply' not in calls.prompts[0]
                snapshot = (await client.get(settings)).json()
                result = await client.put(settings + '/chosen', json={**update,
                    'revision': snapshot['revision'], 'endpoint': 'https://changed.example.test/v1'})
                assert result.is_success, result.text
                assert not load_config(config_path).participants['chosen'].model_written_compaction
                assert (await client.post(url)).status_code == 409
                assert context.prepare(cid, query='next', allow_semantic=False).summary.startswith('User:')
        finally:
            controller._basics_composition = None
            await controller.close()
            store.close()

    asyncio.run(run())
