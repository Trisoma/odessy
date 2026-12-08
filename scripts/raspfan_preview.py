"""Run the source desktop service with real RaspFan and both simulated devices."""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8876)
    parser.add_argument('--simulate-servo', action='store_true',
                        help='Use the explicit local servo simulator; no SSH or GPIO')
    args = parser.parse_args()
    token = os.environ.get("ODESSY_API_TOKEN")
    if not token:
        parser.error("Set an ephemeral ODESSY_API_TOKEN; it is never logged")
    state = args.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True)
    for variable, file in {"SERVERS": "servers.toml", "COLLABORATION": "collaboration.toml",
        "AUDIT": "external-audit.jsonl", "EGRESS": "egress.jsonl", "COMMANDS": "commands.toml",
        "CONFIG": "config.toml"}.items():
        os.environ["ODESSY_" + variable + "_FILE"] = str(state / file)
    os.environ.update(ODESSY_RUNTIME_ENGINE="legacy", ODESSY_DEPLOYMENT="single",
                      ODESSY_SESSION_STATE_DIR=str(state / "sessions"))
    from odessy.devices.preview import create_preview_app
    import uvicorn
    connection = None
    if args.simulate_servo:
        from odessy.devices.servo_simulation import ServoSimulationFleet
        fleet = ServoSimulationFleet(state / 'device-jobs.sqlite', state / 'simulated-mount')
    else:
        from odessy.ssh.identity import resolve_host, read_identity
        from odessy.tools.ssh_executor import SshExecutionConnection, add
        from odessy.devices.raspfan import RaspFanFleet
        binary = shutil.which('ssh')
        if not binary:
            parser.error('OpenSSH is unavailable')
        host = resolve_host('JFan@RaspFan', ssh=binary, port=22)
        identity = read_identity(host, ssh=binary)
        if not identity.known:
            parser.error('RaspFan must already be trusted in your normal SSH profile')
        connection = SshExecutionConnection(host, 'RaspFan', identity.primary_fingerprint,
            binary=binary, public_keys=identity.public_keys)
        add(connection)
        fleet = RaspFanFleet(state / 'device-jobs.sqlite', connection)
    try:
        app = create_preview_app(state, token, fleet=fleet)
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    finally:
        fleet.close()
        if connection is not None:
            from odessy.tools.ssh_executor import disconnect
            disconnect(connection.connection_id)


if __name__ == "__main__":
    main()
