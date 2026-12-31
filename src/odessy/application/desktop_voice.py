"""One explicit coordinator microphone lease; session/broker retain all authority."""
import asyncio
import contextlib
import re
import uuid
from odessy.voice.interaction import resolve_spoken_answer, voice_allowed
from odessy.interaction.phrases import is_cancel

class VoiceError(RuntimeError):
    def __init__(self, public_message, code=409):
        super().__init__(public_message)
        self.public_message = public_message
        self.code = code

class DesktopVoice:
    def __init__(self,audio_factory,*,host,inline_approval_enabled=True):
        self.inline_approval_enabled=inline_approval_enabled
        self.factory=audio_factory;self.host=host;self.audio=None
        self.owner=None;self.capture_id=None;self.expected=None;self.state='idle';self.error=''
        self._epoch=0;self._decoding=False;self._preparing=False;self._speaking=False;self._playback=None;self._draining=None
        self.wake=None;self._wake_controller=None;self._previous_handler=None;self._wake_handler=None
        self.enabled=True;self.reconfiguring=False;self._spoken_pause=None
        self._approval_spoken=set();self._approval_binding=None;self._approval_prompted={}
    @property
    def busy(self):
        return (self.reconfiguring or self.owner is not None or self._playback is not None
                or self._preparing or self._decoding or self._speaking or self._draining is not None)
    def _available(self):
        if not self.enabled:raise VoiceError('Voice is disabled in saved settings.',503)
        if self.reconfiguring:raise VoiceError('Audio settings are being applied; retry when idle.',409)
    @property
    def timing(self):
        """The phase marks of the adapter that owns the current capture or playback.

        One object is shared by the wake adapter and the push-to-talk adapter, so the
        application can time the first engine text on the same turn the audio side
        measured (prompt 13). ``None`` when no audio adapter exists yet.
        """
        if self.wake is not None:return getattr(self.wake,'timing',None)
        return getattr(self.audio,'timing',None) if self.audio is not None else None
    def _report_timing(self,c,snapshot):
        """One bounded phase snapshot; it never carries text, paths or audio."""
        try:c.emit('voice_timing',dict(snapshot))
        except Exception:pass
    def _timing_reporter(self,c):
        return lambda snapshot:self._report_timing(c,snapshot)
    def snapshot(self,controller):
        own=self.owner==controller.id
        return {'supported':self.enabled,'approval_voice_supported':self.inline_approval_enabled,'output_active':self.enabled,'state':self.state if own or self.owner is None else 'busy',
                'capture_id':self.capture_id if own else None,'recorder_host':self.host,
                'message':('Voice is off in Settings.' if not self.enabled else
                           self.error if own or not self.owner else ''), 'mode':'wake' if own and self.wake is not None else 'push_to_talk'}
    def _emit(self,c):c.emit('voice_state',self.snapshot(c))
    async def typed(self,c,active):
        if self.wake is not None and self.owner==c.id:await self.wake.set_typed_turn(active)

    async def start_wake(self,c,submit,stop):
        self._available()
        if self.busy or c.running or c.interactions.pending:raise VoiceError('Finish current work and audio before enabling wake listening')
        self.owner=c.id;self._wake_controller=c;self.state='preparing';self._preparing=True
        self._epoch+=1;epoch=self._epoch;self._emit(c)
        try:
            if self.audio is not None:await self.audio.close()
            self.audio=self.factory()
            def status(message):
                if epoch!=self._epoch:return
                if message=='Voice review unavailable. Use the approval card.':
                    self.error=message;self.state='error';self._emit(c);return
                self.state={'Listening':'listening','Recording speech':'recording','Transcribing speech':'transcribing','Speaking':'speaking'}.get(message,'listening')
                self._emit(c)
            def failure(stage,message):
                if epoch!=self._epoch:return
                if stage == 'voice_unavailable':
                    self.error=message;self._emit(c);return
                self.error='Wake audio unavailable; disable listening and retry, or use text.'
                self.state='error';self._emit(c)
            self.wake=self.audio.make_wake(submit_voice=submit,stop_turn=stop,interactions=c.interactions,
                report_status=status,report_audio_error=failure,
                report_timing=self._timing_reporter(c))
            self._previous_handler=c.interactions.handler
            async def handle(entry):
                from odessy.voice.hybrid import AudioUnavailable
                try:
                    if not voice_allowed(entry):raise AudioUnavailable('This action requires keyboard or authenticated UI confirmation.')
                    if self.wake is None:raise AudioUnavailable('Wake audio stopped; answer in the application.')
                    if entry['kind']=='approval':
                        from .inline_approval import binding, spoken_review
                        from odessy.interaction.phrases import normalize_answer
                        prompt=spoken_review(entry)
                        if not self.inline_approval_enabled or prompt is None:
                            raise AudioUnavailable('Review this request with the buttons in chat.')
                        stamp=binding(entry)
                        ready_stamp=None
                        def on_ready():
                            nonlocal ready_stamp
                            current=self._entry(c,entry['id'])
                            if current is not None and binding({**current,'ready':entry['ready'],
                                    'expires_at':entry['expires_at']})==stamp:
                                ready_stamp=binding(current)
                        c.emit('voice_approval',{'interaction_id':entry['id']})
                        def resolve(text):
                            current=self._entry(c,entry['id'])
                            if (epoch!=self._epoch or self.owner!=c.id or self.wake is None
                                    or current is None or len(c.interactions.pending)!=1
                                    or ready_stamp is None or binding(current)!=ready_stamp or not voice_allowed(current)):
                                return False
                            c.emit('voice_transcript',{'text':c._public(text),'interaction_id':entry['id']})
                            answer=normalize_answer(text)
                            if answer not in ('allow once','reject'):return False
                            c.interactions.resolve_approval(entry['id'],answer=='allow once',channel='voice')
                            return True
                        await self.wake.handle_interaction(entry,prompt=prompt,resolve=resolve,on_ready=on_ready)
                    else:
                        await self.wake.handle_interaction(entry)
                except AudioUnavailable as error:
                    # Preserve the same pending request and stronger-channel gate.
                    if c.interactions.is_pending(entry['id']):c.interactions.mark_ready(entry['id'])
                    c.emit('interaction_unavailable',{'id':entry['id'],'message':str(error)})
            self._wake_handler=handle;c.interactions.handler=handle
            available=await self._owned(c,self.wake.start())
            if epoch!=self._epoch:raise VoiceError('Wake startup superseded',410)
            if not available:raise VoiceError('Wake input unavailable. Check microphone, wake model, VAD and speech dependencies.',503)
            self.state='listening';self.error='';self._emit(c)
            return self.snapshot(c)
        except Exception:
            await self._stop_wake();self.owner=None;self.state='error';self._emit(c);raise
        finally:self._preparing=False

    async def _stop_wake(self):
        wake,self.wake=self.wake,None
        controller,self._wake_controller=self._wake_controller,None
        if controller is not None and wake is not None:
            if controller.interactions.handler is self._wake_handler:controller.interactions.handler=self._previous_handler
        self._previous_handler=None
        self._wake_handler=None
        if wake is not None:await wake.aclose(preserve_turn=True)
        if controller is not None:
            for entry in controller.interactions.pending:
                if controller.interactions.is_pending(entry['id']):controller.interactions.mark_ready(entry['id'])
        if self.audio is not None:await self.audio.close()
        self.audio=None
    async def _owned(self,c,operation,*,owns_audio=None):
        epoch = self._epoch
        if owns_audio is None:
            owns_audio = lambda: self.owner == c.id and self._epoch == epoch
        task=asyncio.create_task(operation)
        try:return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not owns_audio():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise
            self._epoch+=1;self.state='cancelling';self._emit(c)
            async def drain():
                try:
                    await self._cancel_audio()
                    await asyncio.gather(task,return_exceptions=True)
                    await self._cancel_audio()
                finally:
                    self.owner=None;self.capture_id=None;self.expected=None;self.state='idle';self._draining=None;self._emit(c)
            self._draining=asyncio.create_task(drain())
            raise
    def _bind_timing(self,c):
        """Point the capture adapter's phase reports at this session's event stream."""
        bind=getattr(self.audio,'report_timing_to',None)
        if bind is not None:bind(self._timing_reporter(c))
    def _entry(self,c,identifier):
        return next((e for e in c.interactions.pending if e['id']==identifier and c.interactions.is_pending(identifier)),None)
    async def prompt_approval(self,c,identifier):
        from .inline_approval import binding, spoken_review
        self._available()
        if not self.inline_approval_enabled:raise VoiceError('Approval voice is not enabled; use the card.',503)
        entry=self._entry(c,identifier)
        if entry is None:raise VoiceError('Approval expired or changed',410)
        if len(c.interactions.pending)!=1 or not voice_allowed(entry):
            raise VoiceError('Review this request with the buttons in chat.',403)
        stamp=binding(entry)
        key=(c.id,identifier)
        if key in self._approval_spoken:return self.snapshot(c)
        text=spoken_review(entry)
        if text is None:
            raise VoiceError('Review the exact action and arguments in the approval card.',422)
        if self.busy:raise VoiceError('Finish playback or capture before reviewing approval',409)
        self._approval_spoken.add(key)
        epoch=self._epoch
        from odessy.voice.language import reply_voice_scope
        with reply_voice_scope(fixed='en'):
            await self.speak(c,text)
        current=self._entry(c,identifier)
        if epoch==self._epoch and not self.error and current is not None and binding(current)==stamp:
            self._approval_prompted[key]=stamp
        return self.snapshot(c)

    async def start(self,c,expected=None,*,preview=False):
        self._available()
        pending=c.interactions.pending
        if preview and pending:raise VoiceError('Answer the pending interaction before testing speech input')
        entry=self._entry(c,expected) if expected else None
        if pending and entry is None:raise VoiceError('Select the exact pending question or approval before recording')
        if entry is not None and entry['kind']=='approval':
            from .inline_approval import binding, spoken_review
            if not self.inline_approval_enabled:raise VoiceError('Approval voice is not enabled; use the card.',503)
            if (len(pending)!=1 or spoken_review(entry) is None
                    or self._approval_prompted.get((c.id,expected))!=binding(entry)):
                raise VoiceError('Listen to the approval prompt, then use its microphone or the buttons.',403)
        if entry is not None and not voice_allowed(entry):raise VoiceError('This action requires keyboard or authenticated UI confirmation.',403)
        if self.busy:
            pause=self._spoken_pause
            if (entry is None or preview or pause is None or pause[0]!=c.id
                    or self.capture_id is not None or self._decoding or self._preparing
                    or self._draining is not None):
                raise VoiceError('Audio is already owned by another capture or playback')
            await pause[1]()
            if self.busy:raise VoiceError('Playback is still draining; retry the pending interaction')
        if c.running and entry is None:raise VoiceError('Finish or stop the current task before recording')
        self._epoch+=1;epoch=self._epoch;self.owner=c.id;self.expected=expected
        self.capture_id=uuid.uuid4().hex;self.state='preparing';self.error='';self._emit(c)
        self.preview=preview
        try:
            self._preparing=True
            if self.audio is None:self.audio=self.factory()
            self._bind_timing(c)
            await self._owned(c,self.audio.start())
            if epoch!=self._epoch:raise VoiceError('Capture superseded',410)
            if entry is not None:
                c.interactions.mark_ready(entry['id'])
                from .inline_approval import binding
                self._approval_binding=binding(self._entry(c,entry['id']))
            self.state='recording';self._emit(c);return self.snapshot(c)
        except Exception as exc:
            from odessy.voice.native_audio import AudioDeviceUnavailable
            await self._cancel_audio();self.owner=None;self.state='error'
            self.error=('Selected microphone is unavailable. Connect it and retry, or choose a device in Settings > Audio devices.'
                        if isinstance(exc,AudioDeviceUnavailable) else 'Audio input unavailable. Typed input remains available.')
            self._emit(c)
            raise VoiceError(self.error,503) from None
        finally:self._preparing=False
    async def finish(self,c,identifier,submit):
        if self.owner!=c.id or identifier!=self.capture_id or self.state!='recording':raise VoiceError('Capture is stale or already consumed',410)
        self.state='transcribing';self._decoding=True;epoch=self._epoch;self._emit(c)
        try:
            text=await self._owned(c,self.audio.finish())
            if epoch!=self._epoch:raise VoiceError('Transcription superseded',410)
            if not text.strip():raise VoiceError('No speech recognized. Retry recording or type instead.',422)
            c.emit('voice_transcript',{'text':c._public(text),'capture_id':identifier,
                **({'interaction_id':self.expected} if self.expected else {})})
            if self.preview:
                c.emit('voice_test_result',{'text':c._public(text),'source':'speech_input_test'})
            elif self.expected:
                entry=self._entry(c,self.expected)
                if entry is None:raise VoiceError('Interaction already resolved or expired',410)
                if entry['kind']=='approval':
                    from .inline_approval import binding, spoken_review
                    from odessy.interaction.phrases import normalize_answer
                    if len(c.interactions.pending)!=1 or binding(entry)!=self._approval_binding or spoken_review(entry) is None:
                        raise VoiceError('Approval changed. Review the card and record again.',410)
                    decision=normalize_answer(text)
                    if decision not in ('allow once','reject'):
                        raise VoiceError('Not accepted. Say Allow once or Reject, or use the card.',422)
                    c.interactions.resolve_approval(entry['id'],decision=='allow once',channel='voice')
                elif is_cancel(text):await c.stop()
                elif not resolve_spoken_answer(entry,c.interactions,text):raise VoiceError('Answer not accepted. Positive approval requires the exact displayed phrase.',422)
            elif c.interactions.pending:raise VoiceError('A new interaction needs a fresh recording',410)
            elif is_cancel(text):await c.stop()
            else:await submit(c,text)
            self.state='idle';self.error='';return self.snapshot(c)
        except VoiceError as error:
            self.state='error';self.error=str(error);raise
        except Exception:
            self.error='Transcription unavailable. Typed input remains available.';self.state='error'
            raise VoiceError(self.error,503) from None
        finally:
            self._decoding=False
            if self._draining is None:self.owner=None;self.capture_id=None;self.expected=None
            self._emit(c)
    async def _cancel_audio(self):
        if self.wake is not None:await self._stop_wake()
        if self.audio is not None:
            with contextlib.suppress(Exception):await self.audio.cancel()
    async def cancel(self,c,identifier=None):
        if self.owner is not None and self.owner!=c.id:raise VoiceError('Another session owns audio')
        if identifier is not None and identifier!=self.capture_id:raise VoiceError('Capture is stale',410)
        self._epoch+=1;await self._cancel_audio()
        if not self._decoding and not self._preparing and not self._speaking and self._draining is None:self.owner=None;self.capture_id=None;self.expected=None;self.state='idle'
        else:self.state='cancelling'
        self._emit(c);return self.snapshot(c)
    async def stop_playback(self,c):
        if self.owner is not None and self.owner!=c.id:raise VoiceError('Another session owns audio')
        if self.wake is not None:self.wake.stop_speaking()
        elif self._speaking:
            self._epoch+=1
            await self._cancel_audio()
        self._emit(c);return self.snapshot(c)

    async def run_spoken(self,c,run_turn):
        from odessy.voice.language import reply_voice_scope
        with reply_voice_scope():
            return await self._run_spoken(c, run_turn)

    async def _run_spoken(self,c,run_turn):
        """Speak genuine model sentences under one audio lease; never replay work.

        Queue overflow stops streaming and leaves the unspoken final suffix for
        playback after generation. The text queue holds up to eight phrases.
        """
        from odessy.runtime.speech import SpeechStream, speech_scope, speech_phrases
        from odessy.voice.language import current_reply_voice
        route = current_reply_voice()
        self._available()
        if self.busy:raise VoiceError('Finish capture before playback')
        self.owner=c.id;self.state='speaking';self.error='';self._speaking=True
        self._epoch+=1;epoch=self._epoch;self._emit(c)
        loop=asyncio.get_running_loop()
        queue=asyncio.Queue(maxsize=8)
        overflow=False;failed=False;accepting=True
        suspended=False;lease_active=True;speaker_task=None
        heard=SpeechStream(lambda text:None)
        scheduled=SpeechStream(lambda text:None)
        stream_audio=None
        remainder=''

        def record(stream, text):
            stream.begin()
            stream.feed(text)
            stream.end()

        def deliver(text):
            nonlocal overflow
            if not accepting or epoch!=self._epoch or overflow:return
            try:
                queue.put_nowait(text)
            except asyncio.QueueFull:
                overflow=True
            else:
                if stream_audio is not None:
                    record(scheduled, text)

        def emit(text):
            for phrase in speech_phrases(text):
                with contextlib.suppress(RuntimeError):loop.call_soon_threadsafe(deliver,phrase)

        def failed_output(error):
            from odessy.voice.tts import VoiceUnavailable
            nonlocal failed
            failed=True
            self.error=(str(error) if isinstance(error,VoiceUnavailable) else
                        'Audio output unavailable. The text answer was not retried.')
            c.emit('audio_error',{'message':self.error})

        async def say(text):
            if failed or suspended or epoch!=self._epoch:return
            try:
                await self.audio.speak(text)
                if not suspended:
                    record(heard, text)
            except Exception as error:
                failed_output(error)

        async def phrases():
            while not suspended and epoch==self._epoch:
                text=await queue.get()
                if text is None:
                    if not suspended and epoch==self._epoch:
                        for phrase in speech_phrases(remainder):
                            yield phrase
                    return
                yield text

        async def speaker():
            if stream_audio is None:
                while True:
                    text=await queue.get()
                    if text is None:return
                    await say(text)
            else:
                try:
                    await stream_audio(phrases(), lambda text: record(heard, text))
                except Exception as error:
                    failed_output(error)

        async def finish_speaker(task):
            if not task.done():
                finish=asyncio.create_task(queue.put(None))
                try:
                    await asyncio.wait((finish, task), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    if not finish.done():
                        finish.cancel()
                    await asyncio.gather(finish, return_exceptions=True)
            await task

        async def pause_for_answer():
            nonlocal accepting,suspended,lease_active
            if suspended:
                raise VoiceError('Playback is already pausing')
            accepting=False;suspended=True
            await self._cancel_audio()
            if speaker_task is not None and not speaker_task.done():
                await finish_speaker(speaker_task)
            self._speaking=False;self.owner=None;self.state='idle';lease_active=False
            self._emit(c)

        pause_binding=(c.id,pause_for_answer)
        self._spoken_pause=pause_binding

        async def operation():
            nonlocal accepting,failed,speaker_task,suspended,lease_active,epoch,stream_audio,remainder
            try:
                if self.audio is None:self.audio=self.factory()
                self._bind_timing(c)
                stream_audio=getattr(self.audio,'speak_stream',None)
            except Exception:
                failed=True
                self.error='Audio output unavailable. Typed output remains available.'
                c.emit('audio_error',{'message':self.error})
            stream=SpeechStream(emit)
            task=asyncio.create_task(speaker());speaker_task=task
            try:
                with speech_scope(stream):result=await run_turn()
                # Thread-safe deliveries queued by the completed turn precede this fence.
                await asyncio.sleep(0)
                accepting=False
                if route is not None and not stream.emitted and result.final_text.strip():
                    route.language_for(result.final_text)
                if stream_audio is not None and not suspended and epoch==self._epoch:
                    remainder=scheduled.unspoken(result.final_text)
                await finish_speaker(task)
                if suspended:
                    if self.busy:return result
                    self.owner=c.id;self.state='speaking';self._speaking=True
                    lease_active=True;suspended=False;epoch=self._epoch
                    stream_audio=None
                if stream_audio is None:
                    remainder=heard.unspoken(result.final_text)
                    if remainder:await say(remainder)
                return result
            finally:
                accepting=False
                if not task.done():
                    task.cancel()
                    if lease_active and self.owner == c.id and self._epoch == epoch:
                        await self._cancel_audio()
                    await asyncio.gather(task,return_exceptions=True)

        try:
            return await self._owned(c,operation(), owns_audio=lambda:
                lease_active and self.owner == c.id and self._epoch == epoch)
        finally:
            if self._spoken_pause is pause_binding:self._spoken_pause=None
            if lease_active and self.owner == c.id:
                self._speaking=False
                if self._draining is None:self.owner=None;self.state='idle'
            self._emit(c)

    async def announce_background_result(self, c, job_id, *, foreground_idle):
        """Claim only after foreground and native audio agree the moment is idle."""
        recorder = getattr(c, '_conversation_recorder', None)
        if not isinstance(job_id, str) or re.fullmatch(r'[0-9a-f]{32}', job_id) is None:
            raise VoiceError('Invalid background task ID.', 400)
        if recorder is None or not self.enabled:
            return {'status': 'skipped'}
        wake = self.wake
        if not foreground_idle():
            return {'status': 'busy'}
        if wake is None:
            if self.busy:
                return {'status': 'busy'}
        else:
            # In wake mode the adapter already owns the native player. Wait
            # through its follow-up window and any capture/interaction instead
            # of trying to claim that player a second time.
            if self.owner != c.id or self.reconfiguring or self._speaking:
                return {'status': 'busy'}
            if not wake.output_available:
                return {'status': 'skipped'}
            if not wake.background_speech_idle:
                return {'status': 'busy'}
        text = recorder.claim_background_speech(job_id)
        if text is None:
            return {'status': 'skipped'}
        from .conversations.background_results import spoken_result
        text = spoken_result(text)
        if wake is None:
            await self.speak(c, text)
        else:
            self._speaking = True
            self.state = 'speaking'
            self._emit(c)
            try:
                # No await since the native idle check; use the existing wake
                # player directly so wake interruption keeps its normal behavior.
                await wake.speak(text)
            finally:
                self._speaking = False
                if self.wake is wake and self.state == 'speaking':
                    self.state = 'listening'
                    self._emit(c)
        return {'status': 'attempted'}

    async def speak(self,c,text):
        self._available()
        if self.busy:raise VoiceError('Finish capture before playback')
        self.owner=c.id;self.state='speaking';self.error='';self._speaking=True;self._emit(c)
        try:
            if self.audio is None:self.audio=self.factory()
            self._bind_timing(c)
            await self._owned(c,self.audio.speak(text))
        except Exception as exc:
            from odessy.voice.native_audio import AudioDeviceUnavailable
            self.state='error'
            if isinstance(exc, AudioDeviceUnavailable):
                self.error='Selected speaker is unavailable. Connect it and retry, or choose a device in Settings > Audio devices.'
            else:
                self.error='Audio output unavailable. The completed text answer was not retried.'
            c.emit('audio_error',{'message':self.error})
        finally:
            self._speaking=False
            if self._draining is None:
                self.owner=None
                if self.state!='error':self.state='idle'
            self._emit(c)
    async def close(self):
        self._epoch+=1
        if self.wake is not None:await self._stop_wake()
        if self.audio is not None:await self.audio.close()
        if self._draining is not None:
            await asyncio.wait({self._draining},timeout=6)
        self.owner=None


def register_background_result_speech(app, voice):
    """Use the authenticated desktop voice surface; the client never sends text."""
    from fastapi import HTTPException, Request
    from .wire import json_body, only

    @app.post('/v1/sessions/{sid}/voice/background-result')
    async def announce_background_result(sid: str, request: Request):
        body = await json_body(request)
        only(body, {'job_id'})
        sessions = app.state.sessions
        controller = sessions.get(sid)
        if controller is None:
            raise HTTPException(404, 'Session not found')

        def foreground_idle():
            return (sessions.get(sid) is controller and not controller._closed
                    and not app.state.turn_tasks
                    and not any(session.running or session.interactions.pending
                                for session in sessions.values()))

        try:
            return await voice.announce_background_result(controller, body.get('job_id'),
                                                         foreground_idle=foreground_idle)
        except VoiceError as exc:
            raise HTTPException(exc.code, exc.public_message) from None
