"""Bounded explicit capture over existing audio/provider ownership; no agent loop."""
import asyncio
import contextlib
from .capture import CommandAudioStream
from .frames import SAMPLE_RATE
from .hybrid import HybridAudioAdapter
from .tts import VoiceUnavailable

async def _unused(*args):raise RuntimeError('Desktop audio cannot submit model work')

class DesktopAudio:
    def __init__(self,config):
        self.config=config
        self.adapter=HybridAudioAdapter(config,_unused,listen=False)
        self.stream=None;self.reader=None;self.buffer=bytearray();self.stopping=False
        self.errors=[]
        self._voice_unavailable = None
        self.adapter.report_audio_error=self._report_audio_error

    def _report_audio_error(self, stage, message):
        self.errors.append(stage)
        if stage == 'voice_unavailable':
            self._voice_unavailable = message

    def _check_output(self):
        if self._voice_unavailable:
            raise VoiceUnavailable(self._voice_unavailable)
        if self.errors:
            raise RuntimeError('Speech output failed')

    @property
    def timing(self):
        """The phase marks shared by push-to-talk and wake capture (prompt 13)."""
        return self.adapter.timing

    def report_timing_to(self, callback):
        self.adapter.report_timing=callback

    async def start(self):
        if self.reader is not None and not self.reader.done():raise RuntimeError('Previous capture is still draining')
        await self.cancel()
        self.errors.clear();self.buffer.clear();self.stopping=False
        # Stop playback and settle before a fresh recorder is admitted: no pre-cue buffer.
        await asyncio.sleep(self.config.settling_ms/1000)
        from .native_audio import recorder, prepare_device
        await asyncio.to_thread(prepare_device, self.config.audio_input_device, 'input', self.config.audio_backend)
        stream=recorder(self.config,command_factory=CommandAudioStream)
        self.stream=stream
        try:
            await asyncio.to_thread(stream.start)
            self.adapter.begin_capture('push-to-talk')
            self.reader=asyncio.create_task(self._read(stream))
        except BaseException:
            if self.stream is stream:
                self.stream=None
            with contextlib.suppress(Exception):
                await asyncio.to_thread(stream.close)
            raise

    async def _read(self,stream):
        limit=min(self.config.max_utterance_seconds,30)*SAMPLE_RATE*2
        try:
            while not self.stopping and len(self.buffer)<limit:
                chunk=await asyncio.to_thread(stream.read,min(2048,limit-len(self.buffer)))
                if not chunk:break
                self.buffer.extend(chunk)
        except Exception:
            if not self.stopping:self.errors.append('capture')
        finally:
            await asyncio.to_thread(stream.close)

    async def _stop_reader(self):
        self.stopping=True
        stream,self.stream=self.stream,None
        reader=self.reader
        try:
            if stream is not None:await asyncio.to_thread(stream.close)
        finally:
            if reader is not None:
                await asyncio.wait_for(asyncio.shield(reader),6)
                self.reader=None

    async def finish(self):
        await self._stop_reader()
        if self.errors:raise RuntimeError('Microphone capture failed')
        # Recording ended; recognition is the next phase and is timed separately.
        self.adapter.note_capture_end()
        pcm=bytes(self.buffer);self.buffer.clear()
        if not pcm:return ''
        return await self.adapter.transcribe_pcm(pcm)

    async def cancel(self):
        self.adapter.stop_speaking();self.adapter.cancel_transcription()
        await self._stop_reader();self.buffer.clear()

    async def speak(self,text):
        self.errors.clear();self._voice_unavailable=None
        await self.adapter.speak_once(text)
        self._check_output()

    async def speak_stream(self, phrases, on_played):
        self.errors.clear();self._voice_unavailable=None
        await self.adapter.speak_stream_once(phrases, on_played)
        self._check_output()

    def make_wake(self,**options):
        return HybridAudioAdapter(self.config,options['submit_voice'],listen=True,
            stop_turn=options['stop_turn'],interactions=options['interactions'],
            report_status=options['report_status'],report_audio_error=options['report_audio_error'],
            report_timing=options.get('report_timing',lambda snapshot:None),timing=self.timing)

    async def close(self):
        with contextlib.suppress(Exception):await self.cancel()
        await self.adapter.aclose()
