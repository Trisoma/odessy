"""Synthesize validated WAV files using an isolated Piper process."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import tempfile
import threading
import wave

from .tts import TTSResult


class PiperTTS:
    def __init__(self, executable: str, model_path: str, *, timeout: float = 45):
        self.executable = executable
        self.model_path = model_path
        self.timeout = timeout
        self._lock = threading.Lock()
        self._operation = threading.Lock()
        self._process = None
        self._process_model = None
        self._working = False
        self._use_worker = Path(executable).stem.lower().startswith('python')
        self._generation = 0
        self._closed = False

    def _command(self, model, output):
        return [str(Path(self.executable).expanduser()), '--model', str(model),
                '--output_file', str(output)]

    def _worker_command(self, model):
        script = Path(__file__).with_name('piper_worker.py').resolve()
        return [str(Path(self.executable).expanduser()), '-I', '-B', '-X', 'utf8',
                str(script), str(model)]

    def _start(self, model, output):
        return subprocess.Popen(
            self._worker_command(model) if self._use_worker else self._command(model, output),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE if self._use_worker else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **({'creationflags': subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == 'nt' else {'start_new_session': True}),
        )

    def _request(self, process, text, output):
        # A child can stall before reading or acknowledging a request. The deadline
        # covers both pipe operations, and killing the worker releases a blocked pipe.
        completion = queue.Queue(maxsize=1)
        payload = json.dumps([text, str(output.resolve())]).encode('ascii') + b'\n'

        def exchange():
            try:
                process.stdin.write(payload)
                process.stdin.flush()
                completion.put(process.stdout.read(1) == b'1')
            except (OSError, ValueError):
                completion.put(False)

        thread = threading.Thread(target=exchange, daemon=True)
        thread.start()
        try:
            ok = completion.get(timeout=self.timeout)
        except queue.Empty:
            self._terminate(process)
            raise TimeoutError('Piper synthesis timed out') from None
        finally:
            thread.join(timeout=5)
        if not ok:
            raise RuntimeError('Piper failed or was stopped; check the executable, model and dependencies')

    def _reap(self, process):
        if process.poll() is None:
            self._terminate(process)
        process.wait(timeout=5)
        if self._use_worker:
            process.stdin.close()
            process.stdout.close()

    def synthesize(self, text: str, output_path: Path) -> TTSResult:
        return self._synthesize_model(text, output_path, self.model_path)

    def _synthesize_model(self, text, output_path, model_path):
        output_path = Path(output_path)
        process = None
        try:
            with self._lock:
                generation = self._generation
                if self._closed:
                    raise RuntimeError('Piper provider is closed')
            if not text.strip() or len(text) > 16000:
                raise ValueError('Piper requires nonempty text of at most 16000 characters')
            model = Path(model_path).expanduser()
            sidecar = Path(str(model) + '.json')
            if not self.executable or not model.is_file() or not sidecar.is_file():
                raise ValueError('Select an existing Piper executable and ONNX model with its .onnx.json file')
            if sidecar.stat().st_size > 1024 * 1024:
                raise ValueError('Piper model configuration is too large')
            config = json.loads(sidecar.read_text(encoding='utf-8'))
            rate = config.get('sample_rate', config.get('audio', {}).get('sample_rate'))
            if type(rate) is not int or not 8000 <= rate <= 96000:
                raise ValueError('Invalid Piper model configuration sample rate')
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with self._operation, tempfile.TemporaryDirectory(prefix='odessy-piper-', dir=output_path.parent) as folder:
                temporary = Path(folder) / 'speech.wav'
                with self._lock:
                    if self._process is not None and (self._process.poll() is not None
                                                      or self._process_model != model):
                        self._reap(self._process)
                        self._process = None
                    if self._closed or generation != self._generation:
                        raise RuntimeError('Piper synthesis was stopped')
                    process = self._process
                    if process is None:
                        process = self._process = self._start(model, temporary)
                        self._process_model = model
                    self._working = True
                completed = False
                try:
                    text = ' '.join(text.splitlines())
                    if self._use_worker:
                        self._request(process, text, temporary)
                    else:
                        process.communicate((text + '\n').encode('utf-8'), timeout=self.timeout)
                        if process.returncode != 0:
                            raise RuntimeError('Piper failed or was stopped; check the executable, model and dependencies')
                    if not temporary.is_file() or temporary.stat().st_size > 32 * 1024 * 1024:
                        raise ValueError('Piper output is missing or exceeds 32 MiB')
                    with wave.open(str(temporary), 'rb') as wav:
                        if (wav.getnchannels() != 1 or wav.getsampwidth() != 2
                                or wav.getframerate() != rate or not wav.getnframes()):
                            raise ValueError('Piper did not produce the expected mono PCM WAV')
                    with self._lock:
                        if self._closed or generation != self._generation:
                            raise RuntimeError('Piper synthesis was stopped')
                        os.replace(temporary, output_path)
                        completed = True
                        self._working = False
                finally:
                    if not completed or not self._use_worker:
                        try:
                            self._reap(process)
                        finally:
                            with self._lock:
                                self._process = None
                                self._working = False
            return TTSResult(output_path, 'ok')
        except Exception as error:
            return TTSResult(output_path, 'failed', str(error))

    def cancel(self):
        with self._lock:
            self._generation += 1
            if self._working and self._process is not None and self._process.poll() is None:
                self._terminate(self._process)

    @staticmethod
    def _terminate(process):
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def close(self):
        with self._lock:
            self._closed = True
        self.cancel()
        with self._operation:
            if self._process is not None:
                self._reap(self._process)
                self._process = None


class MultilingualPiperTTS(PiperTTS):
    """Select the response voice without falling back to a different language."""

    def __init__(self, executable, model_path, *, voices):
        super().__init__(executable, model_path)
        self._voices = dict(voices)

    def synthesize(self, text, output_path):
        from .language import ReplyVoice, current_reply_voice
        route = current_reply_voice() or ReplyVoice()
        return self.synthesize_language(text, output_path, route.language_for(text))

    def synthesize_language(self, text, output_path, language):
        from .language import LANGUAGES
        model = self._voices.get(language)
        if not model or not Path(model).expanduser().is_file() or not Path(str(model) + '.json').expanduser().is_file():
            label = LANGUAGES.get(language, language) if language != 'und' else 'the reply language'
            return TTSResult(Path(output_path), 'failed',
                             f'Piper voice unavailable for {label}. The text answer is still available.',
                             voice_unavailable=True)
        return self._synthesize_model(text, output_path, model)
