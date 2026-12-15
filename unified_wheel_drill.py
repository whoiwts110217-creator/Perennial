"""Synthetic dependency-using project with four known local wheels; Linux namespace trial."""
import argparse,json,shutil,sys,tempfile
from pathlib import Path
from offline_recovery_demo import TRUSTED,CHECK
from offline_dependencies import plan_wheels,stage_wheels,digest_plan
from python_environment import run,pip_args
from folder_checkpoint import capture
from project_bootstrap import create,review,restore

def drill(wheels,evidence):
    wheels=Path(wheels).resolve(); lock={'schema':'perennial.wheel_lock.v1','wheels':[{'filename':k,'sha256':v} for k,v in TRUSTED.items()]}
    original=plan_wheels(lock,wheels)
    with tempfile.TemporaryDirectory(prefix='perennial-unified-wheel-') as d:
        p=Path(d); source=p/'project'; source.mkdir(); (source/'app.py').write_text(CHECK,encoding='utf8'); (source/'README.md').write_text('Synthetic dependency validation fixture.\n')
        local=p/'local-wheels'; stage_wheels(lock,wheels,digest_plan(original),local)
        env=p/'baseline'; run(sys.executable,['-m','venv',str(env)],p); py=env/'bin/python'
        run(py,pip_args('install','--no-index','--no-deps','--require-hashes','--no-cache-dir','--only-binary=:all:','-r','requirements.lock'),local)
        before=run(py,[str(source/'app.py')],p).strip()
        bundle=p/'bundle'; cap=create(source,py,lock,local,bundle); (source/'app.py').unlink(); damaged=p/'damaged.zip'; capture(source,damaged)
        for path in (source,local,env): shutil.rmtree(path)
        plan=review(bundle,cap['manifest_sha256'],damaged,['app.py']); dest=p/'recovered'; receipt=restore(bundle,cap['manifest_sha256'],damaged,plan,digest_plan(plan),sys.executable,dest)
        after=run(dest/'environment/venv/bin/python',[str(dest/'project/app.py')],p).strip()
        if before!=after or plan_wheels(lock,wheels)!=original or (dest/'INCOMPLETE').exists(): raise RuntimeError('drill mismatch')
        result={'scope':'synthetic two-file application, four real known upstream wheels','capture':cap,'receipt':receipt,'before':before,'after':after,'same_functional_output':True,'baseline_source_environment_and_local_wheels_removed':True,'upstream_wheels_unchanged':True,'isolation':'Linux network namespace loopback only; not filesystem isolation'}
        with open(evidence,'x',encoding='utf8') as f: json.dump(result,f,indent=2,sort_keys=True)
        print(json.dumps(result,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('wheels'); p.add_argument('evidence'); p.add_argument('--confirm-known-wheel-execution',action='store_true',required=True); a=p.parse_args(); drill(a.wheels,a.evidence)
