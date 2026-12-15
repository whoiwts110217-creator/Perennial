"""Exercise two independent local processes and durable replay rejection."""
import json, os, secrets, subprocess, sys, tempfile
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph

with tempfile.TemporaryDirectory() as d:
    root=Path(d); token=secrets.token_hex(24); key=secrets.token_hex(32)
    p=Perennial(root/'app.db',token)
    p.register(token,'private-component',{'private':'not shared'}); save_graph(p,token,{'private-component':[]}); p.close()
    env={**os.environ,'PERENNIAL_HEALTH_KEY':key,'PERENNIAL_OWNER_TOKEN':token}
    inbox=[sys.executable,'durable_receiver.py']; path=['--db',str(root/'inbox.db')]
    subprocess.run(inbox+['init']+path,env=env,check=True,capture_output=True)
    emitted=subprocess.run([sys.executable,'health_agent.py','--db',str(root/'app.db'),'--confirm-share','--samples','1'],env=env,check=True,capture_output=True,text=True).stdout
    accepted=subprocess.run(inbox+['receive']+path,env=env,input=emitted,check=True,capture_output=True,text=True)
    print('Independent emitter -> inbox:',accepted.stdout.strip())
    repeated=subprocess.run(inbox+['receive']+path,env=env,input=emitted,capture_output=True,text=True)
    assert repeated.returncode==1 and 'duplicate' in repeated.stderr
    print('Repeated message after process restart:',repeated.stderr.strip())
    result=subprocess.run(inbox+['status']+path,env=env,check=True,capture_output=True,text=True)
    record=json.loads(result.stdout); assert record['accepted']==1 and 'private-component' not in result.stdout
    print('Persisted status:',result.stdout.strip())
