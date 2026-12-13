import subprocess
import wave

import pytest

from odessy.voice.language import language_instruction, language_scope, resolve_language
from odessy.voice.stt import SpokenTranscript, STTResult, WhisperCppSTT


@pytest.mark.parametrize(('language', 'text', 'name'), [
    ('en', 'Turn on the office fan.', 'English'),
    ('zh', '请打开办公室的风扇。', 'Mandarin Chinese'),
    ('es', 'Enciende el ventilador de la oficina.', 'Spanish'),
    ('fr', 'Bonjour', None),
])
def test_whisper_metadata_routes_unmodified_input(tmp_path, language, text, name):
    path = tmp_path / 'captured.wav'
    with wave.open(str(path), 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\x00\x00' * 16000)

    def run(argv, timeout):
        assert argv[argv.index('-l') + 1] == 'auto'
        assert argv[argv.index('-f') + 1] == str(path)
        assert '-tr' not in argv
        return subprocess.CompletedProcess(
            argv, 0, f'[00:00:00.000 --> 00:00:01.000]  {text}\n',
            f'whisper_full_with_state: auto-detected language: {language} (p = 0.961220)\n',
        )

    stt = WhisperCppSTT('whisper-cli', 'ggml-base.bin', runner=run)
    transcript = SpokenTranscript(stt.transcribe(path))
    assert transcript == text and transcript.language == language
    routed = resolve_language(transcript)
    assert routed.code == language and routed.confident
    with language_scope(routed):
        if name:
            assert f'Reply in {name}' in language_instruction()
            assert 'unless the user explicitly requests another language' in language_instruction()
        else:
            assert 'language of the current user message' in language_instruction()
    assert language_instruction() == ''


@pytest.mark.parametrize('text', [
    'Bonjour', 'Guten Tag', 'Wie geht es dir?', 'Es-tu prêt ?', 'O que posso fazer para ajudar?',
    'Привет', 'مرحبًا', 'नमस्ते',
])
def test_unknown_typed_language_does_not_force_the_last_language(text):
    turn = resolve_language(text, previous='en')
    assert (turn.code, turn.confident) == ('und', False)
    with language_scope(turn):
        assert 'language of the current user message' in language_instruction()


@pytest.mark.parametrize(('text', 'code'), [('Hi', 'en'), ('Hola', 'es'), ('你好', 'zh')])
def test_short_typed_greeting_can_switch_languages(text, code):
    assert resolve_language(text, previous='ja').code == code


@pytest.mark.parametrize(('text', 'code'), [('你好', 'zh'), ('Hola', 'es'), ('Bonjour', 'fr')])
def test_short_spoken_language_switch_does_not_inherit_english(text, code):
    transcript = SpokenTranscript(STTResult(text, 'ok', language=code, language_confidence=0.97))
    routed = resolve_language(transcript, previous='en')
    assert (routed.code, routed.confident) == (code, True)


def test_low_confidence_speech_uses_the_transcript_before_chat_history():
    transcript = SpokenTranscript(STTResult('你好', 'ok', language='en', language_confidence=0.3))
    assert resolve_language(transcript, previous='en').code == 'zh'


def test_japanese_text_with_kanji_does_not_force_chinese():
    with language_scope(resolve_language('今日は何をしますか？', previous='zh')):
        assert 'Reply in Japanese' in language_instruction()


def test_ambiguous_input_inherits_only_the_last_confident_language():
    assert resolve_language('Ok', 'es').code == 'es'
    assert not resolve_language('Ok', 'es').confident
    with language_scope(resolve_language('Ok', 'es')):
        assert 'Reply in Spanish' in language_instruction()
    assert resolve_language('请打开风扇', 'es').code == 'zh'
    assert resolve_language('¿Puedes apagar el ventilador?', 'zh').code == 'es'
    assert resolve_language('Please turn off the fan', 'es').code == 'en'



@pytest.mark.parametrize(('code', 'name', 'text'), [
    ('en', 'English', 'Check Desk Camera.'),
    ('zh', 'Mandarin Chinese', '检查 Desk Camera。'),
    ('es', 'Spanish', 'Revisa Desk Camera.'),
])
def test_cloud_prompt_language_leaves_utterance_and_tool_arguments_exact(code, name, text):
    from odessy.voice.language import TurnLanguage
    from test_cloud_model import QueuedOpenAI, openai_reply

    args = {'alias': 'Desk Camera'}
    model = QueuedOpenAI([openai_reply(calls=[('call-1', 'device__lookup', args)])])
    with language_scope(TurnLanguage(code, True)):
        request = model.propose(text)
    assert request.name == 'device.lookup'
    assert request.arguments == args
    messages = model.payloads[0]['messages']
    assert f'Reply in {name}' in messages[0]['content']
    assert messages[-1]['content'] == text


def test_reply_voice_stays_fixed_across_phrases():
    from odessy.voice.language import ReplyVoice

    route = ReplyVoice(fallback='en', requested='es')
    assert route.language_for('Sí.') == 'es'
    assert route.language_for('That text is in English.') == 'es'


def test_reply_voice_does_not_read_french_with_an_english_voice(tmp_path):
    from odessy.voice.language import ReplyVoice
    from odessy.voice.piper import MultilingualPiperTTS

    route = ReplyVoice(fallback='fr')
    piper = MultilingualPiperTTS('piper', 'english-model.onnx', voices={'en': 'english-model.onnx'})
    language = route.language_for('Bonjour !')
    assert language == 'fr'
    result = piper.synthesize_language('Bonjour !', tmp_path / 'reply.wav', language)
    assert result.voice_unavailable


def test_desktop_multilingual_round_trip(tmp_path, monkeypatch):
    import asyncio
    import os
    from pathlib import Path

    from odessy.application.desktop_voice import DesktopVoice
    from odessy.application.session import SessionController
    from odessy.runtime.types import AgentTurnResult
    from odessy.voice import native_audio
    from odessy.voice.config import VoiceConfig
    from odessy.voice.desktop_audio import DesktopAudio

    assets = os.environ.get('ODESSY_MULTILINGUAL_TEST_ASSETS')
    if not assets:
        pytest.skip('Set ODESSY_MULTILINGUAL_TEST_ASSETS to run real Whisper and Piper offline')
    assets = Path(assets).resolve()
    voices = {
        'en': 'en_US-ljspeech-medium.onnx',
        'zh': 'zh_CN-huayan-medium.onnx',
        'es': 'es_ES-carlfm-x_low.onnx',
    }
    config = VoiceConfig(
        str(assets / 'whisper/Release/whisper-cli.exe'), str(assets / 'ggml-base.bin'),
        None, None, tmp_dir=tmp_path, settling_ms=0, tts_provider='piper',
        tts_executable=str(assets / 'piper-env/Scripts/python.exe'),
        tts_model=str(assets / voices['en']), piper_zh_model=str(assets / voices['zh']),
        piper_es_model=str(assets / voices['es']),
    )
    cases = [
        ('en', 'English', 'voice test', 'This is the English response.'),
        ('zh', 'Mandarin Chinese', '你好', '你好，这是中文回答。'),
        ('es', 'Spanish', 'ventilador', 'Esta es la respuesta en español.'),
    ]
    turns = []
    played = []
    selected = []
    expected = iter([(name, answer) for _, name, _, answer in cases] + [
        ('Spanish', 'Claro, continuamos.'),
        ('English', 'Sí.'),
        ('Mandarin Chinese', '这是中文回答。'),
        ('English', 'This is the English response.'),
    ])

    class ModelDouble:
        async def run_turn(self, text, **kwargs):
            name, answer = next(expected)
            assert f'Reply in {name}' in language_instruction()
            turns.append(text)
            return AgentTurnResult(answer, [])

    class Playback:
        generation = 0

        def stop(self):
            self.generation += 1

        def play(self, path, **kwargs):
            with wave.open(str(path), 'rb') as audio:
                assert audio.getnframes() > 0
                played.append(audio.getframerate())

    from odessy.voice.piper import MultilingualPiperTTS
    synthesize = MultilingualPiperTTS.synthesize_language

    def track_voice(self, text, output_path, language):
        selected.append(language)
        return synthesize(self, text, output_path, language)

    sample_text = {
        'en': 'Hello, this is a voice test on my computer.',
        'zh': '你好，请检查电脑的风扇是否正常工作。',
        'es': 'Hola, por favor enciende el ventilador de la oficina.',
    }
    recording_paths = {}
    fixture_tts = MultilingualPiperTTS(config.tts_executable, config.tts_model,
                                       voices={code: str(assets / name) for code, name in voices.items()})
    try:
        for code, text in sample_text.items():
            recording = assets / f'{code}-probe.wav'
            if not recording.is_file():
                recording = tmp_path / f'{code}-probe.wav'
                generated = fixture_tts.synthesize_language(text, recording, code)
                assert generated.status == 'ok', generated.error
            recording_paths[code] = recording
    finally:
        fixture_tts.close()

    monkeypatch.setattr(MultilingualPiperTTS, 'synthesize_language', track_voice)
    monkeypatch.setattr(native_audio, 'prepare_device', lambda *args: None)

    async def run():
        audio = DesktopAudio(config)
        audio.adapter._player = Playback()
        voice = DesktopVoice(lambda: audio, host='offline-fixture')
        controller = SessionController(model_factory=lambda _: object(), profiles={'local': {}},
                                       agent_factory=lambda *args, **kw: ModelDouble())
        try:
            for code, _, snippet, answer in cases:
                with wave.open(str(recording_paths[code]), 'rb') as recorded:
                    assert recorded.getnchannels() == 1 and recorded.getsampwidth() == 2
                    frame_count = recorded.getnframes()
                    rate = recorded.getframerate()
                    pcm = recorded.readframes(frame_count)
                for i in range(frame_count * 16000 // rate):
                    source = 2 * (i * rate // 16000)
                    audio.buffer.extend(pcm[source:source + 2])
                transcript = await audio.finish()
                assert transcript.language == code
                assert snippet in transcript.casefold()
                result = await voice.run_spoken(controller, lambda: controller.run_turn(transcript))
                assert turns[-1] == transcript and result.final_text == answer
            await controller.run_turn('OK')
            await voice.run_spoken(controller, lambda: controller.run_turn('Please answer in Spanish.'))
            audio.adapter._tts._voices.pop('zh')
            result = await voice.run_spoken(controller, lambda: controller.run_turn('请用中文回答。'))
            assert result.final_text == '这是中文回答。'
            assert 'Piper voice unavailable for Mandarin Chinese' in voice.error
            assert len(played) == 4
            await voice.run_spoken(controller, lambda: controller.run_turn('Please check again.'))
            assert not voice.error
            assert selected == ['en', 'zh', 'es', 'es', 'zh', 'en']
            assert len(played) == 5
            language_events = [event['data'] for event in controller.events
                               if event['type'] == 'transcript' and event['data']['role'] == 'user']
            assert [event['language'] for event in language_events] == ['en', 'zh', 'es', 'es', 'en', 'zh', 'en']
            assert language_events[3]['language_confident'] is False
        finally:
            await voice.close()
            await controller.close()

    asyncio.run(run())
