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
        audio=Speech(text);v=DesktopVoice(lambda:audio,host='fixture',inline_approval_enabled=True)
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
        v=DesktopVoice(lambda:Delayed('Allow once'),host='fixture',inline_approval_enabled=True)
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


@pytest.mark.parametrize('answer,expected', [('Allow once', True), ('Reject', False), ('yes', None), ('hey odessy', None)])
def test_wake_automatically_listens_after_prompt_and_binds_decision(answer, expected):
    async def run():
        from dataclasses import replace
        from test_wake_session import Harness
        h=Harness([]); session=h.build()
        session.options=replace(session.options,settling_ms=0)
        class Wake:
            async def start(self):return True
            async def handle_interaction(self,entry,**review):
                await session.handle_interaction(entry,c.interactions,**review)
            async def aclose(self,**kw):session._closing=True
        class Adapter(Audio):
            def make_wake(self,**kw):return Wake()
        c=controller();v=DesktopVoice(lambda:Adapter(''),host='fixture',inline_approval_enabled=True)
        await v.start_wake(c,lambda *a:None,lambda:None)
        c.interactions.start_turn()
        task=asyncio.create_task(c.interactions.request_approval(DETAILS))
        for _ in range(30):
            await asyncio.sleep(0)
            if c.interactions.pending and c.interactions.pending[0]['ready']:break
        assert session.state=='RECORDING'
        assert h.spoken and 'sim-atlas-001' in h.spoken[0]
        assert 'allow once' not in h.spoken[0].lower()
        h.transcripts=[answer]
        session._capture_pending=(b'synthetic speech',session._turn_id)
        await session._transcribe_pending()
        assert h.transcribed==[b'synthetic speech']
        if expected is None:
            assert c.interactions.pending
            c.interactions.cancel_pending()
        else:assert await task is expected
        await task;await v.close();await c.close()
    asyncio.run(run())

@pytest.mark.parametrize('change',['arguments','expiry','owner','playback'])
def test_wake_stale_or_own_playback_never_grants_permission(change):
    async def run():
        from dataclasses import replace
        from test_wake_session import Harness
        h=Harness([]);session=h.build();session.options=replace(session.options,settling_ms=0)
        playing=asyncio.Event();release=asyncio.Event()
        original=session.speak
        async def speak(text):
            playing.set()
            if change=='playback':await release.wait()
            await original(text)
        session.speak=speak
        class Wake:
            async def start(self):return True
            async def handle_interaction(self,entry,**review):await session.handle_interaction(entry,c.interactions,**review)
            async def aclose(self,**kw):session._closing=True
        class Adapter(Audio):
            def make_wake(self,**kw):return Wake()
        c=controller();v=DesktopVoice(lambda:Adapter(''),host='fixture',inline_approval_enabled=True)
        await v.start_wake(c,lambda *a:None,lambda:None);c.interactions.start_turn()
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await playing.wait()
        if change=='playback':
            await session._submit('Allow once',session._turn_id)
            assert c.interactions.pending
            release.set()
        for _ in range(30):
            await asyncio.sleep(0)
            if c.interactions.pending and c.interactions.pending[0]['ready']:break
        entry=c.interactions.pending[0]
        if change=='arguments':c.interactions._pending[entry['id']][0]['arguments']={'device_id':'other'}
        if change=='expiry':c.interactions._pending[entry['id']][0]['expires_at']=0
        if change=='owner':v.owner='another-chat'
        if change!='playback':await session._submit('Allow once',session._turn_id)
        assert not task.done() or await task is False
        c.interactions.cancel_pending();await task;await v.close();await c.close()
    asyncio.run(run())


def test_changed_request_after_speech_requires_card_and_disabled_gate_never_opens_audio():
    async def run():
        c=controller();c.interactions.start_turn();audio=Audio('Allow once')
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await asyncio.sleep(0)
        entry=c.interactions.pending[0]
        disabled=DesktopVoice(lambda:audio,host='fixture',inline_approval_enabled=False)
        with pytest.raises(VoiceError):await disabled.prompt_approval(c,entry['id'])
        with pytest.raises(VoiceError):await disabled.start(c,entry['id'])
        assert audio.started==0
        voice=DesktopVoice(lambda:audio,host='fixture',inline_approval_enabled=True)
        await voice.prompt_approval(c,entry['id'])
        c.interactions._pending[entry['id']][0]['arguments']={'device_id':'changed'}
        with pytest.raises(VoiceError):await voice.start(c,entry['id'])
        assert audio.started==0 and c.interactions.is_pending(entry['id'])
        c.interactions.cancel_pending();await task;await voice.close();await disabled.close();await c.close()
    asyncio.run(run())


@pytest.mark.parametrize('failure',['playback_failed','playback_stopped'])
def test_failed_or_interrupted_prompt_never_admits_a_voice_decision(failure):
    async def run():
        from dataclasses import replace
        from test_wake_session import Harness
        h=Harness([]);session=h.build();session.options=replace(session.options,settling_ms=0)
        c=controller();c.interactions.start_turn();healthy=True
        async def speak(text):
            nonlocal healthy
            await h.speak(text)
            if failure=='playback_failed':healthy=False
        session.speak=speak
        decision=[]
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await asyncio.sleep(0)
        entry=c.interactions.pending[0]
        review=asyncio.create_task(session.handle_interaction(entry,c.interactions,prompt='Bounded device request',
            resolve=lambda text:decision.append(text) or True,can_listen=lambda:healthy))
        for _ in range(5):await asyncio.sleep(0)
        if failure=='playback_stopped':healthy=False
        await session._submit('Allow once',session._turn_id)
        assert not decision and c.interactions.is_pending(entry['id'])
        review.cancel()
        try:await review
        except asyncio.CancelledError:pass
        c.interactions.cancel_pending();await task;await c.close()
    asyncio.run(run())


@pytest.mark.parametrize('failure',['synthesis','playback'])
def test_real_adapter_failure_keeps_approval_pending(tmp_path,failure):
    async def run():
        from test_hybrid_audio import build,FakeTTS,FakePlayer,wait_until
        c=controller()
        rig=build(tmp_path,broker=c.interactions,
            tts=FakeTTS(status='error' if failure=='synthesis' else 'ok'),
            player=FakePlayer(fail='speaker unavailable' if failure=='playback' else None))
        class Adapter(Audio):
            def make_wake(self,**kwargs):return rig.adapter
        voice=DesktopVoice(lambda:Adapter(''),host='fixture')
        assert voice.snapshot(c)['approval_voice_supported'] is True
        await voice.start_wake(c,lambda *a:None,lambda:None);c.interactions.start_turn()
        task=asyncio.create_task(c.interactions.request_approval(DETAILS))
        await wait_until(lambda:bool(c.interactions.pending and c.interactions.pending[0]['ready']))
        session=rig.adapter._session
        assert session.state=='THINKING'
        await session._submit('Allow once',session._turn_id)
        assert c.interactions.pending and rig.errors
        c.interactions.cancel_pending();await task;await voice.close();await c.close()
    asyncio.run(run())


def test_stopping_manual_prompt_does_not_enable_capture():
    async def run():
        started=asyncio.Event();released=asyncio.Event()
        class Speaker(Audio):
            async def speak(self,text):started.set();await released.wait()
            async def cancel(self):released.set()
        c=controller();c.interactions.start_turn();audio=Speaker('Allow once')
        voice=DesktopVoice(lambda:audio,host='fixture')
        task=asyncio.create_task(c.interactions.request_approval(DETAILS));await asyncio.sleep(0)
        entry=c.interactions.pending[0]
        speech=asyncio.create_task(voice.prompt_approval(c,entry['id']));await started.wait()
        await voice.stop_playback(c);await speech
        with pytest.raises(VoiceError):await voice.start(c,entry['id'])
        assert audio.started==0 and c.interactions.is_pending(entry['id'])
        c.interactions.cancel_pending();await task;await voice.close();await c.close()
    asyncio.run(run())
