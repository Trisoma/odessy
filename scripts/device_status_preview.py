"""Run the opt-in simulated-device source service; no hardware or installed app."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8875)
    args = parser.parse_args()
    state = args.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True)
    os.environ['ODESSY_SERVERS_FILE'] = str(state / 'servers.toml')
    os.environ['ODESSY_COLLABORATION_FILE'] = str(state / 'collaboration.toml')
    os.environ['ODESSY_AUDIT_FILE'] = str(state / 'external-audit.jsonl')
    os.environ['ODESSY_EGRESS_FILE'] = str(state / 'egress.jsonl')
    os.environ['ODESSY_COMMANDS_FILE'] = str(state / 'commands.toml')
    os.environ['ODESSY_CONFIG_FILE'] = str(state / 'config.toml')
    os.environ['ODESSY_RUNTIME_ENGINE'] = 'legacy'
    os.environ['ODESSY_DEPLOYMENT'] = 'single'
    os.environ['ODESSY_SESSION_STATE_DIR'] = str(state / 'sessions')
    token = os.environ.get('ODESSY_API_TOKEN')
    if not token:
        parser.error('Set an ephemeral ODESSY_API_TOKEN; it is never logged.')
    from fastapi import HTTPException
    import uvicorn
    from odessy.application.api import create_app
    from odessy.application.bootstrap import create_controller
    from odessy.devices.simulated import SimulatedFleet, DeviceFixtureModel
    fleet = SimulatedFleet(state / 'device-jobs.sqlite', latency=2.0)
    async def factory(restore=None, runtime=None):
        return await create_controller(workspace=state, model=DeviceFixtureModel(fleet),
            use_fake_model=True, simulated_fleet=fleet, restore=restore,
            durable=True, runtime_selection='legacy')
    app = create_app(factory, token=token, conversations_enabled=True, device_jobs=fleet.service,
        profiles={'current': {'name': 'current', 'model': DeviceFixtureModel.model}})

    @app.get('/v1/preview/devices')
    async def devices():
        from dataclasses import asdict
        return {'devices': [asdict(d) for d in fleet.devices.values()],
                'jobs': [asdict(j) for j in fleet.jobs]}

    @app.post('/v1/preview/devices/{device_id}/disconnect')
    async def disconnect(device_id: str):
        if device_id not in fleet.devices:
            raise HTTPException(404, 'Unknown simulated device')
        fleet.set_connected(device_id, False)
        return {'device_id': device_id, 'connected': False}

    try:
        uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)
    finally:
        fleet.close()


if __name__ == '__main__':
    main()
