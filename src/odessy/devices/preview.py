"""Compose the opt-in fixture service shared by the CLI and integration test."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from odessy.application.durable import RuntimeSessionUnavailable, SessionStore, restore_state
from odessy.application.conversations.store import StorageError
from odessy.runtime_backends.contracts import RuntimeUnavailable
from odessy.runtime_backends.selection import normalize_engine

from odessy.application.api import create_app
from odessy.application.bootstrap import create_controller
from .simulated import DeviceFixtureModel, SimulatedFleet


def create_preview_app(state_dir: Path, token: str, *, fleet: SimulatedFleet, desktop_voice=None):
    state_dir = Path(state_dir).resolve()
    store = SessionStore(state_dir / 'sessions')
    marker = getattr(fleet, 'preview_identity', {'simulation': 'device-preview-v1'})

    async def factory(restore=None, runtime=None):
        if runtime is not None and normalize_engine(runtime) != 'legacy':
            raise RuntimeUnavailable(str(runtime), 'This preview uses the deterministic device fixture only')
        record = None
        prepared = None
        if restore is not None:
            loaded = store.load(restore)
            if not loaded.usable:
                raise RuntimeSessionUnavailable(loaded.verdict, loaded.reason)
            record = loaded.record
            if (record['engine'] != {'name': 'legacy', 'identity': marker}
                    or record['runtime']['workspace'] != str(state_dir)
                    or record.get('profile') != 'current'
                    or record['runtime']['session_id'] != restore):
                raise RuntimeSessionUnavailable('fixture_mismatch', 'Not a compatible device-preview session')
            cid = record.get('conversation_id')
            if not cid:
                raise RuntimeSessionUnavailable('missing_history', 'Preview conversation identity is missing')
            if any(getattr(live, '_conversation_id', None) == cid for live in app.state.sessions.values()):
                raise RuntimeSessionUnavailable('already_open', 'This fixture conversation already has a live session')
            try:
                prepared = app.state.conversations.prepare_resume(cid)
            except (StorageError, KeyError, ValueError) as exc:
                raise RuntimeSessionUnavailable('missing_history', 'Preview conversation cannot be recovered') from exc
            if prepared['conversation']['engine'] != 'legacy' or prepared['conversation']['profile'] != 'current':
                raise RuntimeSessionUnavailable('fixture_mismatch', 'Saved fixture profile changed')

        # Only this stateless fixture can rebuild its context from settled conversation turns.
        # Normal custom sessions still refuse engine-session restore.
        controller = await create_controller(workspace=state_dir, model=DeviceFixtureModel(fleet),
            use_fake_model=True, simulated_fleet=fleet, durable=False, runtime_selection='legacy')
        try:
            controller.profiles = {'current': controller.profiles['current']}
            controller.runtime.identity = dict(marker)
            controller.runtime.capabilities = replace(controller.runtime.capabilities,
                                                       durable_history=True, resume=True)
            controller.durable = store
            if record is None:
                record = store.new_record(controller.id, engine='legacy', workspace=str(state_dir))
                record['engine']['identity'] = dict(marker)
                record['runtime']['session_id'] = controller.id
                record['profile'] = 'current'
            else:
                controller.id = restore
                controller._restored_events(record)
                controller._restore = restore_state(record)
                controller._restore['runtime'] = 'resumed-fixture'
                controller.runtime_resume = {'runtime_session': restore}
                for turn in prepared['turns']:
                    controller.memory.add(turn['user'], turn['assistant'])
            record['closed'] = False
            controller.record = record
            store.save(record)
            return controller
        except BaseException:
            await controller.close()
            raise

    app = create_app(factory, token=token, desktop_voice=desktop_voice, conversations_enabled=True, device_jobs=fleet.service,
        profiles={'current': {'name': 'current', 'model': getattr(fleet, 'model_label', DeviceFixtureModel.model)}})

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
        for controller in tuple(app.state.sessions.values()):
            controller.emit('devices_changed', {})
        return {'device_id': device_id, 'connected': False}

    return app
