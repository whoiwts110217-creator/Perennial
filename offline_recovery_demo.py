"""Offline dependency drill for four locally provisioned, hash-pinned wheels only.
Network namespace is not filesystem isolation. Never use for untrusted wheels.
"""
import argparse,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path
from offline_dependencies import plan_wheels,stage_wheels,digest_plan

TRUSTED={
'latex2pydata-0.5.0-py3-none-any.whl':'f0d357b1f6f335c984fb60333b954b219afc9e91c8cdb59fc7277b233636410d',
'latexminted-0.5.0-py3-none-any.whl':'d77173da13c27f4ba85d66b8562e76633e80145bbf1e5fcacc17327f96ebcd7b',
'latexrestricted-0.6.2-py3-none-any.whl':'1e803643a3834657feaac9a2fc68c84f957480ee6f0f217f811ac603a9bc1f03',
'pygments-2.19.1-py3-none-any.whl':'c9faf9fbd24c86e8f6cc5b77ac1efe4536c4eb7a556f41e7f6d032b25bb9ef8f'}
ROOT='latexminted-0.5.0-py3-none-any.whl'
CHECK='''from importlib.metadata import version
from pygments import highlight
from pygments.lexers import PythonLexer
from pygments.formatters import HtmlFormatter
import latex2pydata, latexrestricted, latexminted
assert [version(n) for n in ('latexminted','latex2pydata','latexrestricted','pygments')]==['0.5.0','0.5.0','0.6.2','2.19.1']
assert '<span' in highlight('print(42)',PythonLexer(),HtmlFormatter())
print('Four distributions verified; imports and syntax highlighting passed.')'''

def drill(source,evidence):
    if not shutil.which('unshare') or not shutil.which('ip'): raise RuntimeError('namespace tooling required')
    lock={'schema':'perennial.wheel_lock.v1','wheels':[{'filename':k,'sha256':v} for k,v in TRUSTED.items()]}
    evidence=Path(evidence).resolve(); logs=[]
    with tempfile.TemporaryDirectory(prefix='perennial-offline-') as t:
        p=Path(t); dest=p/'wheelhouse'; venv=p/'venv'; home=p/'home'; home.mkdir()
        plan=plan_wheels(lock,source); receipt=stage_wheels(lock,source,digest_plan(plan),dest)
        env={'PATH':'/usr/bin:/bin:/usr/sbin:/sbin','HOME':str(home),'TMPDIR':str(p),'LANG':'C.UTF-8','PIP_CONFIG_FILE':os.devnull,'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1'}
        def run(label,args,expect=0):
            proc=subprocess.run(['unshare','-Urn','sh','-ec','ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; exec "$@"','sh',*args],cwd=dest,env=env,capture_output=True,text=True,timeout=45)
            logs.append(f'=== {label} (exit {proc.returncode}) ===\n{proc.stdout}{proc.stderr}')
            if proc.returncode!=expect: raise RuntimeError(label+' failed: '+proc.stdout+proc.stderr)
            return proc.stdout+proc.stderr
        try:
            run('Fresh virtual environment',[sys.executable,'-m','venv',str(venv)])
            py=str(venv/'bin/python'); pip=[py,'-I','-m','pip','--isolated','--disable-pip-version-check']
            install=pip+['install','--no-index','--no-deps','--no-cache-dir','--only-binary=:all:','--require-hashes','--no-compile','-r']
            (dest/'root-only.lock').write_text('./'+ROOT+' --hash=sha256:'+TRUSTED[ROOT]+'\n',encoding='ascii')
            run('Root-only install',install+['root-only.lock'])
            missing=run('Detect missing dependencies',pip+['check'],1)
            assert all(n in missing.lower() for n in ('latex2pydata','latexrestricted','pygments'))
            run('Restore complete pinned wheel set',install+['requirements.lock'])
            run('Validate dependency closure',pip+['check'])
            run('Functional smoke test',[py,'-I','-B','-c',CHECK])
            assert plan_wheels(lock,source)==plan
            result={'schema':'perennial.offline_dependency_drill.v1','staging':receipt,'plan':plan,'runtime':sys.version.split()[0],'missing_dependencies_detected':3,'restored_distributions':4,'pip_check_passed':True,'functional_smoke_test_passed':True,'source_wheels_unchanged':True,'network_isolation':'Linux user/network namespace, loopback only; not filesystem isolation','scope':'known locally provisioned wheels, not arbitrary code'}
            with (evidence/'v0.14-dependency-drill.json').open('x') as f: json.dump(result,f,indent=2)
            print(json.dumps(result,indent=2))
        finally:
            with (evidence/'v0.14-dependency-drill.txt').open('x') as f: f.write('\n'.join(logs))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('source'); p.add_argument('--evidence',required=True); p.add_argument('--confirm-known-wheel-execution',action='store_true'); a=p.parse_args()
    if not a.confirm_known_wheel_execution: p.error('explicit consent required')
    drill(a.source,a.evidence)
