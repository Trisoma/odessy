"""The smoke provider signals stream completion, including client disconnects."""
import importlib.util
from pathlib import Path
import urllib.request
import json
import threading


def test_provider_signals_finished_stream(tmp_path, monkeypatch):
    path=Path(__file__).resolve().parents[1]/'experiments/restructure/harness_compatibility/mock_provider.py'
    spec=importlib.util.spec_from_file_location('voice_mock_provider',path)
    provider=importlib.util.module_from_spec(spec);spec.loader.exec_module(provider)
    finish_stream = threading.Event()
    original_stream = provider.Handler._openai_stream

    def hold_completion(handler, *args):
        original_stream(handler, *args)
        handler.wfile.flush()
        assert finish_stream.wait(5), 'stream cleanup was not released'

    monkeypatch.setattr(provider.Handler, '_openai_stream', hold_completion)
    server,port=provider.serve(tmp_path)
    try:
        prompt='completion regression'
        request=urllib.request.Request(f'http://127.0.0.1:{port}/v1/chat/completions',
            data=json.dumps({'stream':True,'messages':[{'role':'user','content':prompt}]}).encode(),
            headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(request,timeout=5) as response:
            # SSE completion is the terminal event. The socket may reset after it arrives.
            assert any(line.strip() == b'data: [DONE]' for line in response)
        event=server.stream_completions[prompt]
        assert not event.is_set()
        finish_stream.set()
        assert event.wait(2)
    finally:
        finish_stream.set()
        server.shutdown();server.server_close()
