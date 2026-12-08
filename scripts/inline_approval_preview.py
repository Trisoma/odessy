"""Opt-in loopback simulator. Audio is synthetic; no microphone or device is opened."""
import argparse
import threading
import time
from collections import deque
from types import SimpleNamespace
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import uvicorn
from fastapi import Request
from odessy.application.desktop_voice import DesktopVoice
from odessy.devices.preview import create_preview_app
from odessy.devices.simulated import SimulatedFleet

class SimulatedStream:
    def __init__(self):
        self.frames=deque();self.lock=threading.Lock();self.closed=False
    def start(self):self.closed=False
    def read(self,size):
        from odessy.voice.frames import WAKE_FRAME_BYTES
        time.sleep(.04)
        with self.lock:
            return self.frames.popleft() if self.frames else bytes(WAKE_FRAME_BYTES)
    def feed(self):
        from odessy.voice.frames import WAKE_FRAME_BYTES
        with self.lock:
            self.frames.extend([b'\x01'*WAKE_FRAME_BYTES]*6+[bytes(WAKE_FRAME_BYTES)]*40)
    def close(self):self.closed=True


class SimulatedWakeDetector:
    def score(self,pcm):return 0.0
    def reset(self):pass


class SimulatedVad:
    from odessy.voice.frames import VAD_FRAME_BYTES as frame_bytes
    def is_speech(self,pcm):return pcm[:1]==b'\x01'
    def reset(self):pass


class SimulatedRecognizer:
    def __init__(self,audio):
        self.audio=audio;self.ready=threading.Event();self.ready.set();self.calls=0;self.finished=0
    def transcribe(self,path):
        self.calls+=1;text=self.audio.text
        self.ready.wait(15)
        self.finished+=1
        return SimpleNamespace(status='ok',text=text)
    def cancel(self):self.ready.set()


class SimulatedSynthesizer:
    def __init__(self,audio):self.audio=audio
    def synthesize(self,text,path):
        from odessy.voice.session import pcm_to_wav
        self.audio.prompts.append(text);path.write_bytes(pcm_to_wav(bytes(320)))
        return SimpleNamespace(status='ok')


class SimulatedPlayer:
    def __init__(self):
        self.ready=threading.Event();self.ready.set();self.generation=0;self.calls=0;self.hold_next=False
    def play(self,path,*,generation=None):
        self.calls+=1
        if self.hold_next:self.ready.clear();self.hold_next=False
        self.ready.wait(15)
    def stop(self):self.generation+=1;self.ready.set()


class SimulatedAudio:
    def __init__(self,state_dir):
        self.text='Allow once';self.prompts=[];self.starts=0;self.state_dir=state_dir
        self.stream=None;self.wake=None;self.recognizer=SimulatedRecognizer(self);self.player=SimulatedPlayer()
    def make_wake(self,**options):
        from odessy.voice.config import VoiceConfig
        from odessy.voice.hybrid import HybridAudioAdapter
        self.stream=SimulatedStream()
        self.wake=HybridAudioAdapter(
            VoiceConfig(whisper_bin='',whisper_model='',kokoro_model='',kokoro_voices='',
                tmp_dir=self.state_dir/'synthetic-audio',settling_ms=150,stream_speech=False),
            **options,stream_factory=lambda:self.stream,player_factory=lambda:self.player,
            stt_factory=lambda:self.recognizer,tts_factory=lambda:SimulatedSynthesizer(self),
            wake_factory=SimulatedWakeDetector,vad_factory=SimulatedVad)
        return self.wake
    def public(self):
        session=self.wake._session if self.wake is not None else None
        return {'simulated':True,'prompts':list(self.prompts),'starts':self.starts,
            'session_state':session.state if session is not None else None,
            'stt_calls':self.recognizer.calls,'stt_finished':self.recognizer.finished,
            'playback_calls':self.player.calls}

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
    fleet=SimulatedFleet(state/'jobs.sqlite',latency=.1);audio=SimulatedAudio(state)
    voice=DesktopVoice(lambda:audio,host='SIMULATED AUDIO - no hardware',inline_approval_enabled=True)
    app=create_preview_app(state,token,fleet=fleet,desktop_voice=voice)
    @app.get('/v1/preview/audio')
    async def audio_state():return audio.public()
    @app.post('/v1/preview/audio')
    async def audio_text(request:Request):
        data=await request.json()
        if 'text' in data:audio.text=str(data['text'])
        if data.get('hold_stt'):audio.recognizer.ready.clear()
        if data.get('release_stt'):audio.recognizer.ready.set()
        if data.get('hold_playback'):audio.player.hold_next=True
        if data.get('release_playback'):audio.player.ready.set()
        if data.get('feed') and audio.stream is not None:audio.stream.feed()
        return audio.public()
    try:uvicorn.run(app,host='127.0.0.1',port=args.port,access_log=False)
    finally:fleet.close()

