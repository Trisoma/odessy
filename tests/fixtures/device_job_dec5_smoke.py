"""Opt-in contract smoke against the Dec 5 checkout; no files there are modified."""
import argparse
import asyncio
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path
import tempfile

parser=argparse.ArgumentParser()
parser.add_argument('--dec5-source',required=True,type=Path)
args=parser.parse_args()
ours=Path(__file__).resolve().parents[2]/'src'
sys.path.insert(0,str(args.dec5_source/'src'))
import odessy.application
import odessy.devices
# Resolve only these two new modules from Dec 6. All authority, target selection,
# tool contracts, and the actual agent loop come from the unmodified Dec 5 tree.
odessy.application.__path__.append(str(ours/'odessy/application'))
odessy.devices.__path__.append(str(ours/'odessy/devices'))
from odessy.application.artifacts import ArtifactStore
from odessy.devices.jobs import DeviceJobService, DeviceReport
from odessy.devices.job_simulator import SimulatedDeviceTransport
from odessy.devices.simulated import DeviceFleetServer, DeviceFixtureModel, SimulatedFleet
from odessy.authority.policy import OdessyPolicy
from odessy.config.deployment import model_tool_scope
from odessy.runtime.agent_loop import OdessyAgent,ExecutionTarget

async def main(directory):
    store=ArtifactStore(directory/'jobs.sqlite')
    try:
        transport=SimulatedDeviceTransport()
        service=DeviceJobService(store,transport)
        transport.service=service
        fleet=SimulatedFleet()
        plans=[]
        class JobBridge(list):
            # Fixture-only integration seam at Dec 5's already approved append/update.
            def append(self,job):
                admitted=service.admit(job)
                service.dispatch(admitted.session_id,admitted.id)
                super().append(job)
            def __setitem__(self,index,job):
                service.report(job.device_id,DeviceReport(job.id,job.session_id,job.device_id,
                               job.generation,'completed',result=asdict(job)['result']))
                super().__setitem__(index,job)
        fleet.jobs=JobBridge()
        server=DeviceFleetServer(fleet,lambda:'dec5-chat-a')
        async def approve(plan):
            plans.append(plan)
            assert plan['target_identity']['session_id']=='dec5-chat-a'
            assert plan['target_identity']['device_id']=='sim-atlas-001'
            return True
        agent=OdessyAgent(model=DeviceFixtureModel(fleet),policy=OdessyPolicy(directory),
                          mcp_server=ExecutionTarget(server),confirm_action=approve)
        with model_tool_scope(['device.status']):
            result=await agent.run_turn('status on atlas')
        assert len(plans)==len(fleet.jobs)==len(transport.dispatched)==1
        original=fleet.jobs[0]
        saved=service.get(original.session_id,original.id)
        assert saved.state=='completed' and saved.result==asdict(original)['result']
        assert saved.id in result.final_text
        print(json.dumps({'approval_smoke_passed':True,'job':asdict(saved),
            'reply':result.final_text,'dec5_source_sha256':hashlib.sha256(
                (args.dec5_source/'src/odessy/devices/simulated.py').read_bytes()).hexdigest(),
            'fixture_bridge_only':True}))
    finally:
        store.close()

with tempfile.TemporaryDirectory(prefix='odessy-dec5-contract-') as directory:
    asyncio.run(main(Path(directory)))
