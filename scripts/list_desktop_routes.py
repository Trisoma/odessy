"""List routes registered by an isolated desktop API fixture, without serving it."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def routes() -> list[tuple[str, str]]:
    from fastapi.routing import APIRoute
    from odessy.application.api import create_app

    def no_controller():
        raise AssertionError('Route inventory must not start a controller')

    with TemporaryDirectory(prefix='odessy-routes-') as tmp:
        state = Path(tmp)
        env = {
            'ODESSY_HARNESS_HOME': str(state / 'harness'),
            'ODESSY_HARNESS_PROFILE': 'acp',
            'ODESSY_HARNESS_RUNTIME_DIR': '',
            'ODESSY_NODE_TOOLS_DIR': str(state / 'absent-node-tools'),
            'ODESSY_LOCAL_RETRIEVAL_MODEL_DIR': '',
        }
        with patch.dict(os.environ, env):
            app = create_app(
                no_controller, token='route-fixture', config_path=state / 'config.toml',
                monitoring=object(), conversations_enabled=True, hardware=object(),
                device_jobs=object(),
            )
            try:
                return sorted({
                    (route.path, method)
                    for route in app.routes
                    if isinstance(route, APIRoute) and route.path.startswith('/v1/')
                    for method in route.methods
                })
            finally:
                app.state.conversations.store.close()


if __name__ == '__main__':
    for path, method in routes():
        print(f'{method:6} {path}')
