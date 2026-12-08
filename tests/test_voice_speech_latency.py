"""Phrase onset and cancellation through the real audio adapter; no hardware."""
import asyncio
import threading

from odessy.voice.config import VoiceConfig
from odessy.voice.hybrid import HybridAudioAdapter
from odessy.voice.tts import TTSResult


def test_first_phrase_plays_before_last_synthesis_and_stop_discards_lookahead(tmp_path):
    async def run():
        events = []
        second_started, release = threading.Event(), threading.Event()
        class TTS:
            def synthesize(self, text, path):
                events.append(('synth', text))
                path.write_bytes(b'RIFF')
                if text == 'Second sentence.':
                    second_started.set()
                    release.wait(3)
                return TTSResult(path, 'ok')
        class Player:
            generation = 0
            def play(self, path, **kwargs):
                events.append(('play', path.name))
                assert not any(e == ('synth', 'Third sentence.') for e in events)
                adapter.stop_speaking()
                release.set()
            def stop(self): self.generation += 1
        async def submit(*args): return ''
        adapter = HybridAudioAdapter(VoiceConfig(whisper_bin=None, whisper_model=None, kokoro_model=None, kokoro_voices=None, tmp_dir=tmp_path), submit)
        adapter._started = True
        adapter._tts, adapter._player = TTS(), Player()
        await asyncio.wait_for(adapter.speak('First sentence. Second sentence. Third sentence.'), 5)
        assert events[0] == ('synth', 'First sentence.')
        assert sum(e[0] == 'play' for e in events) == 1
        assert not list(tmp_path.glob('*.wav'))
    asyncio.run(run())


def test_phrase_order_and_files_cleaned(tmp_path):
    async def run():
        heard = []
        class TTS:
            def synthesize(self, text, path):
                path.write_text(text)
                return TTSResult(path, 'ok')
        class Player:
            def play(self, path, **kwargs): heard.append(path.read_text())
        async def submit(*args): return ''
        adapter = HybridAudioAdapter(VoiceConfig(whisper_bin=None, whisper_model=None, kokoro_model=None, kokoro_voices=None, tmp_dir=tmp_path), submit)
        adapter._started = True
        adapter._tts, adapter._player = TTS(), Player()
        await adapter.speak('First sentence. Second sentence. Third sentence.')
        assert heard == ['First sentence.', 'Second sentence.', 'Third sentence.']
        assert not list(tmp_path.glob('*.wav'))
    asyncio.run(run())


def test_cancel_does_not_unlink_file_still_owned_by_synthesis(tmp_path):
    async def run():
        entered,release=threading.Event(),threading.Event()
        class TTS:
            def synthesize(self,text,path):
                path.write_bytes(b'RIFF');entered.set();release.wait(3)
                assert path.exists()
                return TTSResult(path,'ok')
        class Player:
            def play(self,*args,**kwargs):raise AssertionError('obsolete speech')
            def stop(self):pass
        async def submit(*args):return ''
        adapter=HybridAudioAdapter(VoiceConfig(None,None,None,None,tmp_dir=tmp_path),submit)
        adapter._started=True;adapter._tts=TTS();adapter._player=Player()
        task=asyncio.create_task(adapter.speak('First. Second.'))
        while not entered.is_set():await asyncio.sleep(.001)
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
        assert list(tmp_path.glob('*.wav'))
        release.set();await adapter._drain_blocking()
        assert not list(tmp_path.glob('*.wav'))
    asyncio.run(run())


def test_long_completed_answers_split_before_later_punctuation():
    from odessy.runtime.speech import speech_phrases
    text=('A long sentence with no early punctuation ' * 30)+'.'
    phrases=list(speech_phrases(text))
    assert len(phrases)>1 and all(len(p)<=161 for p in phrases)
    assert ' '.join(phrases)==text


def test_streamed_desktop_reply_buffers_audio_on_one_native_stream_and_stops(tmp_path, monkeypatch):
    import wave
    from types import SimpleNamespace

    from odessy.application.desktop_voice import DesktopVoice
    from odessy.runtime.speech import current_speech
    from odessy.voice import native_audio
    from odessy.voice.desktop_audio import DesktopAudio

    async def run():
        speaking = asyncio.Event()
        synthesis_ahead = threading.Event()
        unblocked = threading.Event()
        written, opened, aborted = [], [], []
        loop = asyncio.get_running_loop()
        ready = threading.Event()
        block_playback = False

        class TTS:
            def synthesize(self, text, path):
                with wave.open(str(path), 'wb') as wav:
                    wav.setparams((1, 2, 22050, 0, 'NONE', ''))
                    wav.writeframes(bytes([int(text[0]), 0]) * 16)
                if text == '2.' and block_playback:
                    synthesis_ahead.set()
                return TTSResult(path, 'ok')

        class Output:
            def __init__(self, **options):
                opened.append(self)
            def start(self):
                pass
            def write(self, data):
                written.append(data[0])
                if block_playback:
                    assert synthesis_ahead.wait(3), 'The next phrase did not synthesize during playback'
                    ready.set()
                    loop.call_soon_threadsafe(speaking.set)
                    assert unblocked.wait(3), 'The test did not release the native write'
            def abort(self):
                aborted.append(self)
            def close(self):
                pass
            def stop(self):
                pass

        module = SimpleNamespace(RawOutputStream=Output)
        monkeypatch.setattr(native_audio, 'library', lambda: module)
        audio = DesktopAudio(VoiceConfig('', '', '', '', audio_backend='native', tmp_dir=tmp_path))
        audio.adapter.tts_factory = lambda: TTS()
        voice = DesktopVoice(lambda: audio, host='test')
        events = []
        controller = SimpleNamespace(id='audio-test', emit=lambda event, data: events.append(event))

        async def reply(text, *, stop=False):
            stream = current_speech()
            stream.begin()
            stream.feed(text)
            stream.end()
            if stop:
                await asyncio.wait_for(speaking.wait(), 5)
                assert ready.is_set()
                try:
                    await voice.stop_playback(controller)
                    assert not aborted
                finally:
                    unblocked.set()
            return SimpleNamespace(final_text=text)

        try:
            block_playback = True
            text = '1. 2. 3. 4. 5. 6. 7. 8. 9.'
            result = await asyncio.wait_for(voice.run_spoken(controller, lambda: reply(text, stop=True)), 6)
            assert result.final_text == text and written == [1]
            assert aborted == opened
            assert not voice.busy and not list(tmp_path.glob('*.wav'))
            block_playback = False
            await voice.run_spoken(controller, lambda: reply('2. 3. 4.'))
            assert written == [1, 2, 3, 4]
            assert len(opened) == 2
            assert 'audio_error' not in events
        finally:
            await voice.close()

    asyncio.run(run())
