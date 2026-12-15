"""Known-wheel Linux drill. Run in a separate network namespace; no filesystem sandbox."""
import argparse, json, shutil, sys, tempfile
from pathlib import Path
from offline_recovery_demo import TRUSTED, CHECK
from python_environment import capture,rebuild,probe,run,pip_args,digest_plan
from offline_dependencies import plan_wheels,stage_wheels

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('source'); p.add_argument('evidence'); p.add_argument('--confirm-known-wheel-execution',action='store_true',required=True); a=p.parse_args()
    if not __debug__: raise RuntimeError('assertions must be enabled')
    source=Path(a.source).resolve(); lock={'schema':'perennial.wheel_lock.v1','wheels':[{'filename':k,'sha256':v} for k,v in TRUSTED.items()]}
    with tempfile.TemporaryDirectory(prefix='perennial-env-drill-') as t:
        root=Path(t); baseline=root/'baseline'; stage=root/'baseline-wheels'; plan=plan_wheels(lock,source)
        stage_wheels(lock,source,digest_plan(plan),stage)
        run(sys.executable,['-m','venv',str(baseline)],root); py=baseline/'bin/python'
        run(py,pip_args('install','--no-index','--no-deps','--require-hashes','--no-cache-dir','--only-binary=:all:','-r','requirements.lock'),stage)
        before=run(py,['-c',CHECK],root).strip(); manifest=capture(py,lock,source)
        shutil.rmtree(baseline); assert not baseline.exists()
        dest=root/'reconstructed'; receipt=rebuild(manifest,source,sys.executable,dest,digest_plan(manifest))
        after=run(dest/'venv/bin/python',['-c',CHECK],root).strip(); assert before==after and not (dest/'INCOMPLETE').exists()
        result={'manifest':manifest,'receipt':receipt,'baseline_environment_deleted':True,'before_smoke':before,'after_smoke':after,'functional_smoke_equal':True,'wheel_source_unchanged':plan_wheels(lock,source)==plan,'scope':'four known upstream packages, not a recovered complete project','isolation':'run with Linux user/network namespace, loopback only; not filesystem isolation'}
        with open(a.evidence,'x',encoding='utf8') as f: json.dump(result,f,indent=2,sort_keys=True)
        print(json.dumps(result,indent=2))
if __name__=='__main__': main()
