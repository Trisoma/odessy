"""Compare the Documents endpoint with the same labeled files and pinned model."""
import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
import sqlite3
import uuid
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi import FastAPI
from fastapi.testclient import TestClient

from odessy.application.context.composition import build_wave2_services
from odessy.application.conversations.store import ConversationStore

# The labels name a function, so a hit on another chunk in the same file is a miss.
WORKSPACE = {
    'guards.py': '''def authorize_batch(calls, grants):
    """Require a valid grant for every requested operation before dispatch."""
    return all(grants.allows(call.action, call.target) for call in calls)


def scrub_credentials(event):
    """Strip authentication secrets before emitting diagnostics."""
    return redact(event, fields=('api_key', 'password', 'token'))


def verify_source(file, expected_digest):
    """Exclude an excerpt once the underlying bytes differ from the index."""
    return hash_bytes(file.read_bytes()) == expected_digest
''',
    'history.py': '''def restore_checkpoint(snapshot, workspace):
    """Revert tracked files to their saved contents without touching other paths."""
    for relative_path, saved_contents in snapshot.entries():
        workspace.replace(relative_path, saved_contents)


def archive_chat(conversation):
    """Hide a completed thread from the active list while preserving its events."""
    conversation.archived = True


def compact_history(turns):
    """Keep recent dialogue and summarize the older exchanges."""
    return summarize(turns[:-8]), turns[-8:]
''',
    'transport.py': '''def reconnect_remote(host):
    """Reopen the SSH channel after a network interruption."""
    return dial(host, protocol='ssh')


def retry_later(attempt):
    """Space repeated attempts with exponential backoff and jitter."""
    return min(60, 2 ** attempt) + random_fraction()


def cancel_stream(controller):
    """Stop receiving the ongoing reply by interrupting its reader."""
    controller.reader.cancel()
''',
    'desktop.py': '''def select_chat_engine(preferences, engine):
    """Choose the runtime that will generate the next assistant turn."""
    preferences.engine = engine


def display_citation(citation):
    """Render an excerpt with its relative path and source line numbers."""
    return format_excerpt(citation.path, citation.start_line, citation.text)


def restore_layout(settings):
    """Load the saved window dimensions and sidebar positions."""
    return settings.window_state()
''',
    'storage.py': '''def evict_prefix_cache(entries, maximum_age):
    """Discard old cached prompt prefixes to free local disk space."""
    return [entry for entry in entries if entry.age < maximum_age]


def export_transcript(conversation):
    """Serialize user and assistant messages to a portable JSON file."""
    return json.dumps(list(conversation.messages()))


def rotate_logs(log_folder, max_files):
    """Remove the oldest diagnostic logs beyond the retention count."""
    return log_folder.trim_to(max_files)
''',
    'voice.py': '''def capture_microphone(device):
    """Record samples from the selected audio input device."""
    return device.read_frames()


def speak_response(text, synthesizer):
    """Convert assistant text to audio and send it to the speakers."""
    return play(synthesizer.synthesize(text))


def trim_silence(samples):
    """Drop silent samples from the beginning and end of the recording."""
    return trim_quiet_edges(samples)
''',
}

QUERIES = (
    ('en_paraphrase', 'where do we check permissions?', 'guards.py', 'authorize_batch'),
    ('en_paraphrase', 'how do we roll back edits?', 'history.py', 'restore_checkpoint'),
    ('en_paraphrase', 'how is sensitive information masked?', 'guards.py', 'scrub_credentials'),
    ('en_paraphrase', 'how do we slow down when a call fails again?', 'transport.py', 'retry_later'),
    ('en_paraphrase', 'can I abort generation halfway?', 'transport.py', 'cancel_stream'),
    ('en_paraphrase', 'how are outdated search results detected?', 'guards.py', 'verify_source'),
    ('zh_paraphrase', '在哪里检查操作权限？', 'guards.py', 'authorize_batch'),
    ('zh_paraphrase', '如何恢复误改的文件？', 'history.py', 'restore_checkpoint'),
    ('zh_paraphrase', '如何断线后重连远程主机？', 'transport.py', 'reconnect_remote'),
    ('zh_paraphrase', '哪里收集麦克风输入？', 'voice.py', 'capture_microphone'),
    ('zh_paraphrase', '完整的聊天记录怎么导出？', 'storage.py', 'export_transcript'),
    ('zh_paraphrase', '如何防止日志泄露密码？', 'guards.py', 'scrub_credentials'),
    ('symbol', 'authorize_batch', 'guards.py', 'authorize_batch'),
    ('symbol', 'restore_checkpoint', 'history.py', 'restore_checkpoint'),
    ('symbol', 'compact_history', 'history.py', 'compact_history'),
    ('symbol', 'display_citation', 'desktop.py', 'display_citation'),
    ('symbol', 'evict_prefix_cache', 'storage.py', 'evict_prefix_cache'),
    ('symbol', 'trim_silence', 'voice.py', 'trim_silence'),
)


async def read(path):
    data = path.read_bytes()
    return {'text': data.decode(), 'sha256': hashlib.sha256(data).hexdigest()}


def percentile95(times):
    return sorted(times)[math.ceil(len(times) * 0.95) - 1]


def evaluate(root, source, model, repeats):
    import os

    if model is None:
        os.environ.pop('ODESSY_LOCAL_RETRIEVAL_MODEL_DIR', None)
    else:
        os.environ['ODESSY_LOCAL_RETRIEVAL_MODEL_DIR'] = str(model)
    store = ConversationStore(root / 'state.sqlite3')
    try:
        project = store.create_project('Benchmark')['id']
        conversation = store.create(conversation_id=uuid.uuid4().hex, project_id=project, engine='legacy', profile='default',
                                    title='Benchmark')['id']
        wave = build_wave2_services(
            store=store, resolve_conversation_owner=None, resolve_context_workspace=None,
            resolve_project_workspace=lambda *_: str(source),
            read_context_file=lambda _, path: read(source / path),
            session_conversation=lambda _: conversation,
        )
        app = FastAPI()
        wave.registrars[-1](app, None)
        path = f'/v1/projects/{project}'
        expected_status = 'hybrid' if model else 'keyword'
        with TestClient(app) as client:
            start = perf_counter()
            for file in WORKSPACE:
                response = client.post(f'{path}/documents', json={
                    'session_id': 'bench', 'service_instance_id': 'bench', 'path': file,
                })
                response.raise_for_status()
            indexing_ms = (perf_counter() - start) * 1000
            timings, per_query = [], []
            valid, returned = 0, 0
            for trial in range(repeats):
                for group, query, expected_path, symbol in QUERIES:
                    start = perf_counter()
                    response = client.get(f'{path}/retrieve', params={
                        'query': query, 'session_id': 'bench', 'limit': 5,
                    })
                    timings.append((perf_counter() - start) * 1000)
                    response.raise_for_status()
                    result = response.json()
                    assert result['search_status'] == expected_status, result['search_status']
                    if trial:
                        continue
                    ranking = []
                    for citation in result['citations']:
                        text = WORKSPACE[citation['path']]
                        lines = text.splitlines(keepends=True)
                        first, last = citation['start_line'], citation['end_line']
                        valid += (1 <= first <= last <= len(lines)
                                  and citation['text'] == ''.join(lines[first - 1:last])
                                  and citation['source_hash'] == hashlib.sha256(text.encode()).hexdigest())
                        returned += 1
                        ranking.append((citation['path'], citation['symbol_name']))
                    target = expected_path, symbol
                    per_query.append({'group': group, 'query': query, 'target': target,
                                      'rank': ranking.index(target) + 1 if target in ranking else None})
            groups = ('all', 'en_paraphrase', 'zh_paraphrase', 'symbol')
            recall = {}
            for group in groups:
                cases = [r for r in per_query if group == 'all' or r['group'] == group]
                recall[group] = [sum(r['rank'] is not None for r in cases), len(cases)]
            return {'recall_at_5': recall, 'citation_accuracy': [valid, returned],
                    'indexing_ms': round(indexing_ms, 2),
                    'query_median_ms': round(median(timings), 2),
                    'query_p95_ms': round(percentile95(timings), 2), 'queries': per_query}
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model_dir', type=Path)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    with TemporaryDirectory(prefix='odessy-retrieval-') as temp:
        root = Path(temp)
        source = root / 'source'
        source.mkdir()
        for name, text in WORKSPACE.items():
            (source / name).write_bytes(text.encode())
        report = {'python': platform.python_version(), 'platform': platform.platform(),
                  'sqlite': sqlite3.sqlite_version, 'repeats': args.repeats,
                  'keyword': evaluate(root / 'keyword', source, None, args.repeats),
                  'hybrid': evaluate(root / 'hybrid', source, args.model_dir.resolve(), args.repeats)}
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
