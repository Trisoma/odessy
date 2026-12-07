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
    import uvicorn
    from odessy.devices.preview import create_preview_app
    from odessy.devices.simulated import SimulatedFleet
    fleet = SimulatedFleet(state / 'device-jobs.sqlite', latency=2.0, include_laptop=True)
    app = create_preview_app(state, token, fleet=fleet)

    try:
        uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)
    finally:
        fleet.close()


if __name__ == '__main__':
    main()
