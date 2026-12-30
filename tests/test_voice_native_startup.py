"""Windows native imports must finish before the HTTP service starts workers."""
import asyncio
import threading

from odessy.voice import native_audio


def test_windows_audio_imports_are_initialized_on_the_main_thread(monkeypatch):
    monkeypatch.setattr(native_audio.sys, 'platform', 'win32')
    imported = []

    def load(name):
        assert threading.current_thread() is threading.main_thread()
        imported.append(name)

    monkeypatch.setattr(native_audio.importlib, 'import_module', load)
    assert native_audio.prepare_native_dependencies() == ()
    assert imported == [
        'numpy', 'openwakeword.model', 'openwakeword.vad',
        'onnxruntime', 'sounddevice', 'kokoro_onnx',
    ]


def test_missing_optional_audio_does_not_prevent_text_service_startup(monkeypatch):
    monkeypatch.setattr(native_audio.sys, 'platform', 'win32')

    def missing(name):
        raise ImportError('optional library unavailable')

    monkeypatch.setattr(native_audio.importlib, 'import_module', missing)
    assert 'numpy' in native_audio.prepare_native_dependencies()


def test_non_windows_keeps_existing_lazy_audio_imports(monkeypatch):
    monkeypatch.setattr(native_audio.sys, 'platform', 'linux')
    monkeypatch.setattr(native_audio.importlib, 'import_module',
                        lambda name: (_ for _ in ()).throw(AssertionError(name)))
    assert native_audio.prepare_native_dependencies() == ()


def test_voice_dependencies_are_prepared_before_serving_requests(monkeypatch, tmp_path):
    import uvicorn
    from fastapi import FastAPI
    from odessy.application import api, serve

    order = []
    monkeypatch.setattr(native_audio, 'prepare_native_dependencies',
                        lambda: order.append('native imports') or ())
    monkeypatch.setenv('ODESSY_COLLABORATION_FILE', str(tmp_path / 'peers.toml'))
    app = FastAPI()
    monkeypatch.setattr(api, 'create_app', lambda *args, **kwargs: app)
    monkeypatch.setattr(uvicorn, 'Config', lambda *args, **kwargs: object())

    class Server:
        def __init__(self, configuration):
            order.append('server')

        async def serve(self):
            order.append('requests')

    monkeypatch.setattr(uvicorn, 'Server', Server)
    asyncio.run(serve.run_server(token='fixture', workspace=tmp_path,
                                 desktop_voice=object()))
    assert order == ['native imports', 'server', 'requests']
    assert '/v1/sessions/{sid}/voice/background-result' in app.openapi()['paths']


def test_wake_model_and_vad_construction_do_not_block_the_loop(monkeypatch, tmp_path):
    from odessy.voice import hybrid
    from odessy.voice.config import VoiceConfig

    wake = tmp_path / 'wake.onnx'
    wake.touch()
    config = VoiceConfig('', '', '', '', wake_model=wake)
    release_wake = threading.Event()
    release_vad = threading.Event()
    order = []

    def construct(label, started, released, loop):
        assert threading.current_thread() is not threading.main_thread()
        order.append(label)
        loop.call_soon_threadsafe(started.set)
        assert released.wait(2), 'The event loop could not advance during initialization'
        return object()

    monkeypatch.setattr(native_audio.sys, 'platform', 'win32')
    adapter = hybrid.HybridAudioAdapter(config, None, stream_factory=object, stt_factory=object)

    async def exercise():
        loop = asyncio.get_running_loop()
        wake_started, vad_started = asyncio.Event(), asyncio.Event()
        monkeypatch.setattr(hybrid, 'OpenWakeWordDetector',
                            lambda *args: construct('wake', wake_started, release_wake, loop))
        monkeypatch.setattr(hybrid, 'SileroSpeechDetector',
                            lambda **kwargs: construct('vad', vad_started, release_vad, loop))
        pending = asyncio.create_task(adapter._ensure_components())
        try:
            await asyncio.wait_for(wake_started.wait(), 3)
            assert not pending.done()
            release_wake.set()
            await asyncio.wait_for(vad_started.wait(), 3)
            assert not pending.done()
            release_vad.set()
            assert await pending
            assert await adapter._ensure_components()
        finally:
            release_wake.set()
            release_vad.set()
            await asyncio.gather(pending, return_exceptions=True)

    asyncio.run(exercise())
    assert order == ['wake', 'vad']
