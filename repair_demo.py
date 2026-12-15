"""Self-contained simulated repair and owner-approved rollback demonstration."""
import json, tempfile
from pathlib import Path
from perennial import Perennial
from validated_repair import review_repair, apply_repair

def main():
    with tempfile.TemporaryDirectory() as tmp:
        token='demo-only-owner-123456789'; p=Perennial(Path(tmp)/'demo.db',token)
        try:
            good={'kind':'source-text','source':'def transform(x): return x + 1'}
            old={'kind':'source-text','source':'def transform(x): return x + 2'}
            p.register(token,'core',good); snap=p.checkpoint(token,'core'); p.write(token,'core',old); p.set_mode(token,'core','dormant')
            cases=[[0,1],[5,6]]; plan=review_repair(p,token,'core',snap,cases)
            result=apply_repair(p,token,'core',snap,cases,approved_review=plan,confirm=True)
            assert p.read(token,'core')==good
            print(json.dumps({'validated_results':plan['results'],'repair':result}))
            back=result['rollback_checkpoint']; cases=[[0,2],[5,7]]; plan=review_repair(p,token,'core',back,cases)
            result=apply_repair(p,token,'core',back,cases,approved_review=plan,confirm=True)
            assert p.read(token,'core')==old and p.status(token,'core')['mode']=='dormant'
            print(json.dumps({'rollback':result,'original_state_restored':True}))
        finally: p.close()
if __name__=='__main__': main()
