"""Run the isolated Devices monitor preview with the Go test worker."""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path


HOST_IDS = ('host_' + 'a' * 64, 'host_' + 'b' * 64)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--monitor', type=Path, required=True)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8895)
    args = parser.parse_args()
    token = os.environ.get('ODESSY_API_TOKEN')
    if not token:
        parser.error('Set a temporary ODESSY_API_TOKEN.')
    state = args.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True)
    switches = state / 'dashboard-connections'
    switches.mkdir(exist_ok=True)
    os.environ['FAKEWORKER_DASHBOARD'] = '1'
    os.environ['FAKEWORKER_DASHBOARD_SWITCHES'] = str(switches)
    os.environ['ODESSY_CONFIG_FILE'] = str(state / 'config.toml')

    import uvicorn
    from fastapi import HTTPException
    from odessy.application.api import create_app
    from odessy.monitoring.settings import MonitoringSettings
    from odessy.monitoring.supervisor import MonitoringSupervisor

    async def no_chat_sessions():
        raise HTTPException(404, 'This preview only serves monitoring.')

    settings = MonitoringSettings(
        enabled=True,
        binary=str(args.monitor.resolve(strict=True)),
        link_binary=str(args.worker.resolve(strict=True)),
        state_dir=str(state),
        host_ids=HOST_IDS,
    )
    app = create_app(no_chat_sessions, token=token, monitoring=MonitoringSupervisor(settings),
                     config_path=state / 'config.toml')
    connected_after = {host_id: None for host_id in HOST_IDS}

    @app.get('/v1/preview/monitor-connections')
    async def list_connections():
        return {host_id: {'connected': not (switches / host_id).exists(),
                          'connected_after': connected_after[host_id]}
                for host_id in HOST_IDS}

    @app.put('/v1/preview/monitor-connections/{host_id}/{action}')
    async def change_connection(host_id: str, action: str):
        if host_id not in HOST_IDS or action not in ('connect', 'disconnect'):
            raise HTTPException(404, 'Unknown preview device or action.')
        switch = switches / host_id
        if action == 'disconnect':
            switch.touch()
        elif switch.exists():
            connected_after[host_id] = datetime.now(timezone.utc).isoformat()
            switch.unlink()
        return await list_connections()

    uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)


if __name__ == '__main__':
    main()
