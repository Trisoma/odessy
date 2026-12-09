"""Loopback-only Ollama fixture for the Windows compaction integration test."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

calls = []
injected_through = 0


class Model(BaseHTTPRequestHandler):
    def do_GET(self):
        self._reply(f'{len(calls)},{injected_through}'.encode())

    def do_POST(self):
        global injected_through
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        message = request['messages'][-1]['content']
        if message.startswith('Odessy: compact'):
            assert request['model'] == 'compaction-fixture' and not request.get('tools')
            assert len(request['messages']) == 1
            through = 3 if 'Short prompt 3.' in message else 1
            calls.append(through)
            reply = (f'## Active goal\nKeep checkpoint {through}.\n## Verified facts\nFixture.\n'
                     '## Decisions\nNone reported.\n## Open questions\nNone reported.')
        else:
            if 'Read the older-turn summary.' in message:
                history = json.dumps(request['messages'])
                if 'Keep checkpoint 3' in history:
                    injected_through = 3
            reply = json.dumps({'type': 'final', 'text': 'Fixture reply.'})
        self._reply(json.dumps({'message': {'role': 'assistant', 'content': reply}, 'done': True}).encode() + b'\n')

    def _reply(self, body):
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 18780), Model).serve_forever()
