"""Compose the opt-in fixture service shared by the CLI and integration test."""
from __future__ import annotations

from pathlib import Path

from odessy.application.api import create_app
from odessy.application.bootstrap import create_controller
from .simulated import DeviceFixtureModel, SimulatedFleet


def create_preview_app(state_dir: Path, token: str, *, fleet: SimulatedFleet):
    async def factory(restore=None, runtime=None):
        return await create_controller(workspace=state_dir, model=DeviceFixtureModel(fleet),
            use_fake_model=True, simulated_fleet=fleet, restore=restore,
            durable=True, runtime_selection='legacy')

    app = create_app(factory, token=token, conversations_enabled=True, device_jobs=fleet.service,
        profiles={'current': {'name': 'current', 'model': DeviceFixtureModel.model}})

    from dataclasses import asdict
    from fastapi import HTTPException

    @app.get('/v1/preview/devices')
    async def devices():
        return {'devices': [asdict(d) for d in fleet.devices.values()],
                'jobs': [asdict(j) for j in fleet.jobs]}

    @app.post('/v1/preview/devices/{device_id}/disconnect')
    async def disconnect(device_id: str):
        if device_id not in fleet.devices:
            raise HTTPException(404, 'Unknown simulated device')
        fleet.set_connected(device_id, False)
        return {'device_id': device_id, 'connected': False}

    return app
