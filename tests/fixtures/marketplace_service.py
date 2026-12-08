"""Isolated marketplace acceptance service with a deterministic local model."""
import json,os,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'src'))
from odessy.application.api import create_app
from odessy.application.session import SessionController
from odessy.runtime_backends.harness.resources import compose_profile
import uvicorn
work=root/'.verification/marketplace'/f'app-e2e-{os.getpid()}'
work.mkdir(parents=True,exist_ok=True)
workspace=work/'workspace';workspace.mkdir(exist_ok=True)
os.environ.update({
 'ODESSY_HARNESS_EXE':os.environ['ODESSY_HARNESS_EXE'],
 'ODESSY_HARNESS_HOME':str(work/'home'), 'ODESSY_HARNESS_WORKSPACE':str(workspace),
 'ODESSY_CLOUD_API_KEY':'local-fixture-not-a-secret','ODESSY_HARNESS_TOOLS':'on',
 'ODESSY_HARNESS_TOOL_PYTHON':sys.executable, 'ODESSY_MONITORING':'off',
})
compose_profile(work/'home/profiles/acp')
class Provider(BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def do_POST(self):
  payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  messages=payload['messages'];tools=payload.get('tools',[])
  names=[(t.get('function')or t).get('name') for t in tools]
  results=[m.get('content') for m in messages if m['role']=='tool']
  with (work/'provider-requests.jsonl').open('a',encoding='utf8') as out:out.write(json.dumps({'tools':names,'results':results})+'\n')
  call=None
  if results:text='Native calculator result: '+str(results[-1])
  elif 'calculate' in names:text='I will use the installed native calculate tool.';call={'name':'calculate','arguments':json.dumps({'expression':'137*29'})}
  else:text='The native calculate plugin is unavailable in this fresh session.'
  self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Connection','close');self.end_headers()
  def send(delta,finish=None):
   data={'id':'local-fixture','object':'chat.completion.chunk','created':int(time.time()),'model':'local-fixture','choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
   self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode());self.wfile.flush()
  send({'role':'assistant','content':text})
  if call:send({'tool_calls':[{'index':0,'id':'calc1','type':'function','function':call}]})
  send({},'tool_calls' if call else 'stop');self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush();self.close_connection=True
provider=ThreadingHTTPServer(('127.0.0.1',18777),Provider)
threading.Thread(target=provider.serve_forever,daemon=True).start()
profile={'name':'local-provider-fixture','adapter':'cloud','provider':'custom','model':'local-fixture','endpoint':'http://127.0.0.1:18777/v1'}
def factory(runtime=None):
 return SessionController(model_factory=lambda name:object(),agent_factory=lambda *a,**k:None,profiles={'local-provider-fixture':profile},selected_profile='local-provider-fixture',runtime_selection=runtime or 'harness')
app=create_app(factory,token='marketplace-local-validation',profiles={'local-provider-fixture':profile}, conversations_enabled=True, config_path=work/'profile.env')
try:uvicorn.run(app,host='127.0.0.1',port=18776,access_log=True,log_level='info')
finally:provider.shutdown();provider.server_close()
