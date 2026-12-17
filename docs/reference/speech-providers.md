# Speech providers

The Windows installer recommends **Piper** for CPU speech output and retains
**Kokoro** as a selectable alternative; Whisper.cpp supplies optional speech input.
Automatic setup installs the selected engine and model after consent. See
[voice components](../setup/voice-components.md) and the [Piper connector](../ui/piper-connection.md).
Older headless/runtime configuration defaults still name Kokoro; explicitly select
`piper` when using those advanced interfaces. Existing Kokoro paths/session caching
remain supported. Capture, wake detection, VAD, approvals and playback are independent
of the selected speech provider.

For Kokoro, use `ODESSY_ONNX_PROVIDER=auto` to select an available provider or
`cpu` to force CPU. Auto can fall back to CPU; an explicit accelerator failure
remains visible. See the [ONNX selector](../../src/odessy/voice/onnx_runtime.py)
and [wiring tests](../../tests/test_onnx_runtime_wiring.py) for priority and session
options. Odessy does not install accelerator packages automatically.

The audio owner calls TTS serially for bounded phrases, with one phrase of
lookahead while the current WAV plays. Providers must support repeated calls;
they are not invoked concurrently for different phrases of the same answer.
Temporary files remain owned until blocking calls finish, including after Stop.
See [latency measurements](../ui/voice-performance.md).

## Configuration

Select trusted, installed Python factories in the same interpreter as Odessy:

```sh
export ODESSY_STT_PROVIDER=my_speech:make_stt
export ODESSY_TTS_PROVIDER=my_speech:make_tts
export ODESSY_STT_EXECUTABLE=/opt/speech/bin/transcribe
export ODESSY_STT_MODEL=/opt/speech/models/recognition.bin
export ODESSY_TTS_MODEL=/opt/speech/models/synthesis.bin
python -m odessy voice --listen
```

The optional `ODESSY_TTS_EXECUTABLE` has the same purpose. Factories receive the
complete `VoiceConfig`; generic executable/model fields are passed through, not
interpreted as shell commands. A custom factory is trusted code and must implement
its provider-specific command-line/API protocol. Odessy does not install plugins,
models or their dependencies automatically. Keep credentials in the provider's
secure configuration/environment, never in the selector or model path.

Use `ODESSY_STT_PROVIDER=whisper.cpp` and `ODESSY_TTS_PROVIDER=kokoro` to restore
defaults. Existing WHISPER/KOKORO settings still configure those providers.
Custom providers do not require unused default-provider assets.

## Interface

Implement synchronous WAV-file methods returning the existing result dataclasses:

```python
from odessy.voice.stt import STTResult
from odessy.voice.tts import TTSResult
from odessy.voice.providers import SpeechCapabilities

class MySTT:
    capabilities = SpeechCapabilities()  # WAV; no native streaming/cancellation

    def __init__(self, config):
        self.model = config.stt_model
        self.executable = config.stt_executable

    def transcribe(self, audio_path):
        # Read audio_path; run your engine with a timeout and argv, never shell=True.
        text = your_engine(audio_path, self.model)
        return STTResult(text, 'ok' if text.strip() else 'empty')

    def close(self):
        pass  # release owned sessions/processes only

def make_stt(config):
    return MySTT(config)
```

Follow the [STT and TTS protocols](../../src/odessy/voice/providers.py). Synthesis
must produce a playable WAV at the requested path. Report speech failures as
failures, not as blank audio; ordinary text remains available on synthesis failure.

If you advertise cancellation, make `cancel()` prompt and safe to call during
synthesis or transcription. Clean up partial initialization if a factory raises.
Set finite engine/network timeouts: Odessy cannot forcibly terminate a blocking
Python thread. The [provider tests](../../tests/test_speech_providers.py) exercise
invalid results, cancellation and cleanup; they do not qualify third-party code.

Sentence-by-sentence speech streaming uses the same `synthesize` method. Native
chunked audio streaming is not negotiated or consumed; `streaming` is descriptive,
not a promise of pipeline support. Only WAV-file capabilities are accepted.

Embedded applications may instead register a callable using
`register_stt('my-stt', factory)` / `register_tts('my-tts', factory)` before starting
Odessy. Explicit module factories need no registration/bootstrap changes.

## Setup and validation

Headless setup accepts `--voice --stt-provider module:factory --tts-provider
module:factory`, plus `--stt-executable`, `--stt-model`, `--tts-executable`, and
`--tts-model`. Selection JSON uses the corresponding snake_case fields under
`voice`. Existing setup review/export/state binding applies. Default asset and
component checks are conditional on the selected provider. Doctor and setup do
not import or contact custom providers: reported asset presence is not inference,
network, audio or compatibility acceptance. The desktop's builtin asset editor
is not a generic third-party provider picker; configure custom providers through
setup JSON/headless export or the existing environment configuration.

Mock integration and existing Whisper/Kokoro regression tests run without audio
hardware. Real microphones, speakers, providers and Jetson need separate checks.
