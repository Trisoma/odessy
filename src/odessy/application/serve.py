"""Loopback HTTP server composition; optional dependencies stay lazy."""
from __future__ import annotations

import asyncio
import ipaddress
import os
from pathlib import Path
import sys


def validate_binding(host, port):
    if host != 'localhost':
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError('The HTTP server requires a loopback host (127.0.0.1, ::1, or localhost)')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('The HTTP server port must be between 1 and 65535')
    return host, port


def create_desktop_app(*, workspace, backend=None, token=None, use_fake_model=False,
                       runtime_configuration=None, desktop_voice=None, voice_configuration=None,
                       usage_history=None, hardware=None, monitoring=None, model=None):
    from odessy.application.api import create_app
    from odessy.application.bootstrap import create_controller
    from odessy.collaboration.config import load_config
    turn_lock = asyncio.Lock()

    async def factory(restore=None, runtime=None):
        return await create_controller(workspace=workspace, use_fake_model=use_fake_model, model=model,
                                       backend=backend, turn_lock=turn_lock, restore=restore,
                                       runtime_selection=runtime, hardware=hardware)

    def profiles():
        config = load_config()
        from odessy.models.cloud_model import CLOUD_PROVIDERS
        chosen = backend or os.environ.get('ODESSY_MODEL_BACKEND', 'lfm')
        label = (os.environ.get('ODESSY_CLOUD_MODEL') or CLOUD_PROVIDERS[chosen].default_model) if chosen in CLOUD_PROVIDERS else os.environ.get('ODESSY_MODEL_NAME') or os.environ.get('ODESSY_OLLAMA_MODEL') or chosen
        return {'current': {'name': 'current', 'provider': chosen, 'model': 'fake' if use_fake_model else label},
                'auto': {'name': 'auto', 'adapter': 'auto'},
                'local': {'name': 'local', 'adapter': 'lfm'},
                **{name: profile.public_dict() for name, profile in config.participants.items()}}

    app = create_app(factory, config=load_config(), profiles=profiles, runtime_configuration=runtime_configuration,
                      desktop_voice=desktop_voice, token=token, usage_history=usage_history, conversations_enabled=True,
                      voice_configuration=voice_configuration, monitoring=monitoring, hardware=hardware,
                      device_jobs=hardware.service if hardware is not None else None)
    if desktop_voice is not None:
        from .desktop_voice import register_background_result_speech
        register_background_result_speech(app, desktop_voice)
    return app


async def run_server(*, host='127.0.0.1', port=8765, use_fake_model=False,
                     backend=None, token=None, workspace=None, watch_stdin=False,
                     print_token=True, runtime_configuration=None, desktop_voice=None, voice_configuration=None):
    host, port = validate_binding(host, port)
    token = token if token is not None else os.environ.get('ODESSY_API_TOKEN') or None
    if print_token and not token:
        raise ValueError('Set ODESSY_API_TOKEN before starting the manual HTTP server; credentials are never printed to logs.')
    if desktop_voice is not None:
        from odessy.voice.native_audio import prepare_native_dependencies
        unavailable = prepare_native_dependencies()
        if unavailable:
            print('[odessy] Optional audio libraries unavailable: ' + ', '.join(unavailable)
                  + '. Typed input remains available.', file=sys.stderr, flush=True)
    try:
        import uvicorn
    except ImportError as exc:
        raise RuntimeError('Install odessy[ui] to run the HTTP server') from exc
    from odessy.application.conversations.store import default_store_path
    from odessy.devices.hardware import HardwareFleet
    from odessy.models.usage import set_usage_history
    from odessy.models.usage_history import UsageHistory, default_history_path

    workspace = Path(workspace or Path.cwd()).resolve()
    profile = default_store_path().parent
    profile.mkdir(parents=True, exist_ok=True)
    history = UsageHistory(default_history_path())
    hardware = HardwareFleet(profile / 'device-jobs.sqlite')
    try:
        app = create_desktop_app(workspace=workspace, backend=backend, token=token, use_fake_model=use_fake_model,
                                 runtime_configuration=runtime_configuration, desktop_voice=desktop_voice,
                                 voice_configuration=voice_configuration, usage_history=history, hardware=hardware)
    except BaseException:
        hardware.close()
        raise
    set_usage_history(history)
    address = f'[{host}]' if ':' in host else host
    print(f'[odessy] HTTP API: http://{address}:{port}', file=sys.stderr, flush=True)
    if print_token:
        print('[odessy] Authentication uses the configured API token; its value is not logged.', file=sys.stderr, flush=True)
    print('[odessy] Open / for diagnostics; send Authorization: Bearer <token> on every /v1 request.',
          file=sys.stderr, flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, access_log=False, log_level='warning'))

    if watch_stdin:
        # The owning desktop keeps this pipe open; EOF means it is gone, so the
        # coordinator must not outlive the application that started it.
        import threading

        def watch():
            try:
                while raw := sys.stdin.buffer.readline(65537):
                    # The owned desktop may rotate session-only credentials.
                    # This private channel is not an HTTP/pairing operation.
                    from odessy.credentials import acknowledge_startup
                    import io
                    acknowledge_startup(io.BytesIO(raw), sys.stdout)
            except (OSError, ValueError, RuntimeError):
                pass
            server.should_exit = True

        threading.Thread(target=watch, name='odessy-parent-watch', daemon=True).start()

    try:
        await server.serve()
    finally:
        hardware.close()
        set_usage_history(None)
        from odessy.tools.lan_executor import clear
        clear()
