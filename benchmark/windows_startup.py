"""Compare authenticated coordinator readiness using the same Windows install and Python.

Run with --help for paths. Each sample uses a fresh process and an isolated
profile; no model is called and no desktop window is launched. Do not run this
probe against an installation undergoing maintenance.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import statistics
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

CHILD = '''
import asyncio, os, sys
from odessy.setup.installed import spec
from odessy.application.serve import run_server
from odessy.application.desktop_voice import DesktopVoice
from odessy.voice.desktop_audio import DesktopAudio
from odessy.voice.config import VoiceConfig
assert spec(sys.argv[1])['version']
voice = DesktopVoice(lambda: DesktopAudio(VoiceConfig('', '', '', '', tts_provider='piper')), host='startup-probe')
asyncio.run(run_server(port=int(sys.argv[2]), token=os.environ['ODESSY_API_TOKEN'],
                       workspace=sys.argv[3], use_fake_model=True, desktop_voice=voice,
                       watch_stdin=True, print_token=False))
'''


def one(python, source, install, profile):
    profile.mkdir(parents=True)
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    token = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if not k.startswith('ODESSY_')}
    env.update(USERPROFILE=str(profile), HOME=str(profile), APPDATA=str(profile),
               LOCALAPPDATA=str(profile), ODESSY_API_TOKEN=token,
               ODESSY_CONFIG_FILE=str(profile / 'missing.env'),
               PYTHONPATH=str(source), PYTHONDONTWRITEBYTECODE='1')
    workspace = profile / 'workspace'
    workspace.mkdir()
    req = Request(f'http://127.0.0.1:{port}/v1/capabilities', headers={'Authorization': 'Bearer ' + token})
    with (profile / 'coordinator.log').open('wb') as log:
        start = time.perf_counter()
        with subprocess.Popen([str(python), '-s', '-c', CHILD, str(install), str(port), str(workspace)],
                              env=env, cwd=workspace, stdin=subprocess.PIPE, stdout=log, stderr=log) as child:
            try:
                while time.perf_counter() - start < 40 and child.poll() is None:
                    try:
                        with urlopen(req, timeout=.3) as response:
                            if response.status == 200:
                                return time.perf_counter() - start
                    except (URLError, TimeoutError, ConnectionError):
                        time.sleep(.025)
                raise RuntimeError(f'Coordinator did not become ready: {profile / "coordinator.log"}')
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('python', type=Path, help='installed Windows Python executable')
    parser.add_argument('base', type=Path, help='baseline checkout src directory')
    parser.add_argument('candidate', type=Path, help='candidate checkout src directory')
    parser.add_argument('install', type=Path, help='installed root, read only')
    parser.add_argument('output', type=Path, help='new directory for isolated profiles and logs')
    parser.add_argument('--runs', type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('--runs must be positive')
    groups = {'base': [], 'candidate': []}
    for i in range(args.runs):
        for label in (('base', 'candidate') if i % 2 == 0 else ('candidate', 'base')):
            source = getattr(args, label).resolve()
            result = one(args.python.resolve(), source, args.install.resolve(), args.output.resolve() / f'{label}-{i}')
            groups[label].append(result)
            print(f'{label} {i}: {result:.3f} s', flush=True)
    medians = {label: statistics.median(values) for label, values in groups.items()}
    print(json.dumps({'runs': groups, 'medians': medians,
                      'improvement_pct': 100 * (1 - medians['candidate'] / medians['base'])}))


if __name__ == '__main__':
    main()
