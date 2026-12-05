"""Reproduce device uncertainty and image bytes without hardware or model calls."""
import argparse
import hashlib
import json
import sys
import tempfile
import uuid
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from odessy.application.artifacts import ArtifactStore
from odessy.devices.jobs import DeviceJobService
from odessy.devices.job_simulator import SimulatedDeviceTransport, fixture_png


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=['unconfirmed', 'image', 'both'], default='both')
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args()
    directory = args.output_dir or Path(tempfile.mkdtemp(prefix='odessy-device-simulation-'))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'jobs.sqlite'
    if path.exists():
        parser.error('Choose a fresh output directory; existing job databases are never overwritten')
    store = ArtifactStore(path)
    transport = SimulatedDeviceTransport()
    service = DeviceJobService(store, transport)
    transport.service = service
    results = []
    for case in (['unconfirmed', 'image'] if args.case == 'both' else [args.case]):
        device = 'sim-atlas-001' if case == 'unconfirmed' else 'sim-nova-002'
        identity = SimpleNamespace(id=uuid.uuid4().hex, session_id='simulation-session', device_id=device,
            alias='atlas' if case == 'unconfirmed' else 'nova', generation=1, operation='device.status' if case == 'unconfirmed' else 'device.image')
        job = service.admit(identity)
        service.dispatch(job.session_id, job.id)
        if case == 'unconfirmed':
            transport.disconnect(device)
            job = service.get(job.session_id, job.id)
            assert job.state == 'unconfirmed'
        else:
            job = transport.complete(job, image=True)
            data = service.read_artifact(job.session_id, job.id, job.artifact)
            assert data == fixture_png()
            (directory / 'verified-result.png').write_bytes(data)
        results.append(asdict(job))
    store.close()
    store = ArtifactStore(path)
    restored = DeviceJobService(store, transport)
    for value in results:
        job = restored.get(value['session_id'], value['id'])
        assert asdict(job) == value
        if job.artifact:
            assert restored.read_artifact(job.session_id, job.id, job.artifact) == fixture_png()
    store.close()
    receipt = {'simulated_only': True, 'database': str(path.resolve()), 'jobs': results,
               'image_sha256': hashlib.sha256(fixture_png()).hexdigest() if any(j['artifact'] for j in results) else None,
               'reload_verified': True}
    (directory / 'receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
