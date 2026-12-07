"""Opt-in loopback simulator. Audio is synthetic; no microphone or device is opened."""
import argparse
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import uvicorn
from fastapi import Request
from odessy.application.desktop_voice import DesktopVoice
from odessy.devices.preview import create_preview_app
from odessy.devices.simulated import SimulatedFleet

class SimulatedAudio:
    def __init__(self):self.text='Allow once';self.prompts=[];self.starts=0
    async def start(self):self.starts+=1
    async def finish(self):return self.text
    async def cancel(self):pass
    async def close(self):pass
    async def speak(self,text):self.prompts.append(text)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--port',type=int,default=18879)
    args=parser.parse_args();state=args.state_dir.resolve();state.mkdir(parents=True,exist_ok=True)
    for key,name in {'SERVERS_FILE':'servers.toml','COLLABORATION_FILE':'collaboration.toml','AUDIT_FILE':'audit.jsonl','EGRESS_FILE':'egress.jsonl','COMMANDS_FILE':'commands.toml','CONFIG_FILE':'config.toml'}.items():
        os.environ['ODESSY_'+key]=str(state/name)
    os.environ['ODESSY_RUNTIME_ENGINE']='legacy';os.environ['ODESSY_DEPLOYMENT']='single'
    os.environ['ODESSY_INTERACTION_RESPONSE_TIMEOUT']='300'
    token=os.environ['ODESSY_API_TOKEN']
    fleet=SimulatedFleet(state/'jobs.sqlite',latency=.1);audio=SimulatedAudio()
    voice=DesktopVoice(lambda:audio,host='SIMULATED AUDIO - no hardware',inline_approval_enabled=True)
    app=create_preview_app(state,token,fleet=fleet,desktop_voice=voice)
    @app.get('/v1/preview/audio')
    async def audio_state():return {'simulated':True,'prompts':audio.prompts,'starts':audio.starts}
    @app.post('/v1/preview/audio')
    async def audio_text(request:Request):
        data=await request.json();audio.text=str(data.get('text',''));return {'simulated':True}
    try:uvicorn.run(app,host='127.0.0.1',port=args.port,access_log=False)
    finally:fleet.close()

