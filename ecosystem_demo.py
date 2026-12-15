"""Local simulated health exchange and record restoration."""
import json, secrets, tempfile
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph
from validated_repair import review_repair, apply_repair
from ecosystem import export_health,receive_health,report

with tempfile.TemporaryDirectory() as tmp:
    token=secrets.token_hex(24); key=secrets.token_bytes(32)
    p=Perennial(Path(tmp)/'db',token)
    try:
        source={'kind':'source-text','source':json.dumps({'format':'record-transform-v1','operations':[{'op':'trim','field':'name'}]})}
        p.register(token,'core',source); snap=p.checkpoint(token,'core'); p.register(token,'ui',{})
        save_graph(p,token,{'core':[],'ui':['core']})
        p.set_mode(token,'core','dormant')
        p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
        print('Before:',json.dumps(report(p,token),sort_keys=True))
        message=export_health(p,token,key,confirm=True)
        seen={}; print('Simulated Spider accepted:',json.dumps(receive_health(message,key,seen),sort_keys=True))
        cases=[[{'name':' a '},{'name':'a'}],[{'name':' b '},{'name':'b'}]]
        r=review_repair(p,token,'core',snap,cases,validator='record-transform-v1')
        print('Repair:',json.dumps(apply_repair(p,token,'core',snap,cases,approved_review=r,confirm=True,validator='record-transform-v1'),sort_keys=True))
        assert p.read(token,'core')==source
        p.set_mode(token,'core','active')
        print('After explicit owner resume:',json.dumps(report(p,token),sort_keys=True))
    finally: p.close()
