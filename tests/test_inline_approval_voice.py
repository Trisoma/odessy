import asyncio
import pytest
from odessy.application.desktop_voice import DesktopVoice, VoiceError
from odessy.application.inline_approval import spoken_review
from test_desktop_voice import Audio, controller

DETAILS = {'prompt': 'Take one photo on atlas.', 'operation': 'device.image',
           'target_identity': {'alias': 'atlas', 'device_id': 'sim-atlas-001'},
           'arguments': {'device_id': 'sim-atlas-001'}, 'risk': 'medium'}

@pytest.mark.parametrize('text,decision', [('Allow once', True), ('Reject', False),
    ('yes', None), ('', None), ('hey odessy', None), ('please allow once', None),
    ('Allow atlas to take one photo?', None), ('approve this action', None)])
def test_strict_bound_voice_response(text, decision):
    async def run():
        c=controller();c.interactions.start_turn();spoken=[]
        class Speech(Audio):
            async def speak(self,text):spoken.append(text)
        audio=Speech(text);v=DesktopVoice(lambda:audio,host='fixture')
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await asyncio.sleep(0)
        entry=c.interactions.pending[0]
        await v.prompt_approval(c,entry['id']);await v.prompt_approval(c,entry['id'])
        assert len(spoken)==1 and 'sim-atlas-001' in spoken[0]
        capture=await v.start(c,entry['id'])
        if decision is None:
            with pytest.raises(VoiceError):await v.finish(c,capture['capture_id'],None)
            assert c.interactions.is_pending(entry['id'])
            c.interactions.cancel_pending()
        else:
            await v.finish(c,capture['capture_id'],None)
            assert await task is decision
            with pytest.raises(VoiceError):await v.finish(c,capture['capture_id'],None)
        await task;await v.close();await c.close()
    asyncio.run(run())

@pytest.mark.parametrize('change',['arguments','expires_at','switch','playback'])
def test_stale_and_playback_never_authorize(change):
    async def run():
        c=controller();other=controller();c.interactions.start_turn()
        class Delayed(Audio):
            async def speak(self,text):await asyncio.sleep(.04)
        v=DesktopVoice(lambda:Delayed('Allow once'),host='fixture')
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await asyncio.sleep(0)
        e=c.interactions.pending[0]
        if change=='playback':
            speech=asyncio.create_task(v.prompt_approval(c,e['id']));await asyncio.sleep(.01)
            with pytest.raises(VoiceError):await v.start(c,e['id'])
            await speech
        else:
            await v.prompt_approval(c,e['id']);cap=await v.start(c,e['id'])
            if change=='switch':
                await v.cancel(c)
                with pytest.raises(VoiceError):await v.finish(other,cap['capture_id'],None)
            else:
                raw=c.interactions._pending[e['id']][0]
                if change=='arguments':raw['arguments']={'device_id':'other'}
                else:raw['expires_at']=0
                with pytest.raises(VoiceError):await v.finish(c,cap['capture_id'],None)
        assert not task.done() or await task is False
        c.interactions.cancel_pending();await task;await v.close();await c.close();await other.close()
    asyncio.run(run())

def test_secret_or_shell_is_card_only():
    assert spoken_review({**DETAILS,'operation':'run_command','arguments':{'command':'secret'}}) is None
    assert spoken_review({**DETAILS,'arguments':{'device_id':'sim-atlas-001','token':'secret'}}) is None
