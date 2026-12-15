"""Bounded trusted Python venv capture and offline reconstruction.
Not a sandbox. Only run trusted interpreters and reviewed universal wheels.
"""
import argparse, hashlib, json, os, re, subprocess, sys
from pathlib import Path
from bootstrap import BootstrapError
from offline_dependencies import plan_wheels, stage_wheels, digest_plan
from folder_checkpoint import chain

PROBE = r'''
import hashlib, importlib.metadata as m, json, platform, sys, sysconfig
from pathlib import Path
base=Path(sys._base_executable).resolve()
print(json.dumps({'runtime':{'implementation':sys.implementation.name,'version':sys.version,'platform':sys.platform,'machine':platform.machine(),'abi':sysconfig.get_config_var('SOABI'),'base_sha256':hashlib.file_digest(base.open('rb'),'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(base.read_bytes()).hexdigest()},'venv':sys.prefix!=sys.base_prefix,'packages':[{'name':d.metadata['Name'],'version':d.version,'editable':bool(json.loads(d.read_text('direct_url.json') or '{}').get('dir_info',{}).get('editable'))} for d in m.distributions()] if 'runtime-only' not in sys.argv else []}))
'''
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z',re.ASCII)
VERSION = re.compile(r'[0-9][A-Za-z0-9.!+_]*\Z',re.ASCII)

def norm(name):
    if not isinstance(name,str): raise BootstrapError('invalid distribution name')
    name=re.sub(r'[-_.]+','-',name).lower()
    if not NAME.fullmatch(name): raise BootstrapError('invalid distribution name')
    return name

def run(py,args,cwd):
    # Strip inherited Python, pip, proxy and credential environment settings.
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','TMPDIR','PATH','LANG','LC_ALL') if k in os.environ}
    env.update(PIP_CONFIG_FILE=os.devnull,PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1')
    p=subprocess.run([str(Path(py).absolute()),'-I','-B',*args],cwd=cwd,env=env,capture_output=True,text=True,timeout=120)
    if p.returncode: raise BootstrapError('trusted Python command failed (exit %d): %s'%(p.returncode,(p.stderr or p.stdout)[-4000:]))
    return p.stdout

def probe(py,cwd):
    info=json.loads(run(py,['-c',PROBE],cwd)); packages={}
    for d in info['packages']:
        n=norm(d['name']); v=d['version']
        if n in packages or d['editable'] or not isinstance(v,str) or not VERSION.fullmatch(v):
            raise BootstrapError('duplicate, editable or unsupported distribution: '+n)
        packages[n]=v
    if len(packages)>101: raise BootstrapError('package inventory exceeds limit')
    return {'runtime':info['runtime'],'venv':info['venv'],'packages':packages}

def pip_args(*args): return ['-m','pip','--isolated','--disable-pip-version-check',*args]

def match_wheels(packages, plan):
    if not isinstance(packages,dict) or not 1<=len(packages)<=101 or any(norm(k)!=k or not isinstance(v,str) or not VERSION.fullmatch(v) for k,v in packages.items()): raise BootstrapError('invalid package inventory')
    if 'pip' not in packages: raise BootstrapError('pip seed not present')
    expected={k:v for k,v in packages.items() if k!='pip'}
    supplied={}
    for item in plan['wheels']:
        name,version,*_=item['filename'].split('-'); n=norm(name)
        if n in supplied: raise BootstrapError('duplicate wheel distribution')
        supplied[n]=version
    if supplied!=expected:
        raise BootstrapError('wheel inventory differs from installed packages: missing=%s extra=%s version_mismatch=%s'%(sorted(expected.keys()-supplied.keys()),sorted(supplied.keys()-expected.keys()),sorted(k for k in expected.keys()&supplied.keys() if expected[k]!=supplied[k])))

def wheel_plan(lock,source):
    if lock=={'schema':'perennial.wheel_lock.v1','wheels':[]}:
        return {'schema':'perennial.offline_wheel_plan.v1','wheels':[],'installation_authorized':False,'dependency_resolution_verified':False}
    return plan_wheels(lock,source)

def capture(py,lock,source):
    source=Path(source).absolute(); chain(source)
    observed=probe(py,source)
    if not observed['venv']: raise BootstrapError('capture requires a trusted dedicated virtual environment')
    plan=wheel_plan(lock,source); match_wheels(observed['packages'],plan)
    run(py,pip_args('check'),source)
    if probe(py,source)!=observed or wheel_plan(lock,source)!=plan: raise BootstrapError('capture inputs changed')
    return {'schema':'perennial.python_environment.v1','runtime':observed['runtime'],'packages':observed['packages'],'wheel_lock':lock,'wheel_plan_sha256':digest_plan(plan),'baseline_pip_check':True}

def rebuild(manifest,source,base_python,destination,approved):
    if not isinstance(manifest,dict) or set(manifest)!={'schema','runtime','packages','wheel_lock','wheel_plan_sha256','baseline_pip_check'} or manifest['schema']!='perennial.python_environment.v1' or manifest['baseline_pip_check'] is not True: raise BootstrapError('invalid environment manifest')
    if digest_plan(manifest)!=approved: raise BootstrapError('reviewed manifest digest mismatch')
    source=Path(source).absolute(); chain(source)
    plan=wheel_plan(manifest['wheel_lock'],source)
    if digest_plan(plan)!=manifest['wheel_plan_sha256']: raise BootstrapError('wheel plan changed')
    match_wheels(manifest['packages'],plan)
    dest=Path(os.path.abspath(destination)); chain(dest.parent)
    if dest.is_relative_to(source) or source.is_relative_to(dest): raise BootstrapError('destination must be separate from wheel source')
    if os.path.lexists(dest): raise FileExistsError(str(dest))
    base=json.loads(run(base_python,['-S','-c',PROBE,'runtime-only'],source))
    if base['runtime']!=manifest['runtime']: raise BootstrapError('runtime identity differs; supply matching trusted interpreter')
    dest.mkdir(mode=0o700,exist_ok=False)
    marker=dest/'INCOMPLETE'; marker.write_text('Do not use this environment until verification succeeds.\n',encoding='utf8')
    # Never delete failed evidence or relocate a venv (launchers use absolute paths).
    staged=dest/'wheelhouse'; venv=dest/'venv'
    if plan['wheels']: stage_wheels(manifest['wheel_lock'],source,digest_plan(plan),staged)
    run(base_python,['-m','venv',str(venv)],dest)
    py=venv/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    seed=probe(py,dest)
    if seed['runtime']!=manifest['runtime'] or not seed['venv'] or seed['packages'].get('pip')!=manifest['packages']['pip']: raise BootstrapError('venv seed runtime or pip mismatch')
    if plan['wheels']:
        run(py,pip_args('install','--no-index','--no-deps','--no-cache-dir','--only-binary=:all:','--require-hashes','--no-compile','-r','requirements.lock'),staged)
    actual=probe(py,dest)
    if actual!={'runtime':manifest['runtime'],'venv':True,'packages':manifest['packages']}: raise BootstrapError('rebuilt environment inventory mismatch')
    check=run(py,pip_args('check'),dest)
    if wheel_plan(manifest['wheel_lock'],source)!=plan: raise BootstrapError('source wheel inventory changed')
    receipt={'schema':'perennial.python_environment_receipt.v1','manifest_sha256':approved,'runtime':actual['runtime'],'packages':actual['packages'],'pip_check':check.strip(),'exact_package_versions':True,'project_functionality_verified':False,'network_policy':'pip --no-index; not OS network isolation','rollback':'Retain original; discard new environment only after review.'}
    with (dest/'receipt.json').open('x',encoding='utf8') as f: json.dump(receipt,f,indent=2,sort_keys=True)
    marker.unlink(); return receipt

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('capture'); c.add_argument('python'); c.add_argument('wheel_lock'); c.add_argument('wheel_source'); c.add_argument('output'); c.add_argument('--confirm-trusted-python',action='store_true',required=True)
    b=sub.add_parser('rebuild'); b.add_argument('manifest'); b.add_argument('wheel_source'); b.add_argument('base_python'); b.add_argument('destination'); b.add_argument('--approve',required=True); b.add_argument('--confirm-trusted-execution',action='store_true',required=True)
    a=p.parse_args()
    if a.cmd=='capture':
        m=capture(a.python,json.loads(Path(a.wheel_lock).read_text(encoding='utf8')),a.wheel_source)
        with open(a.output,'x',encoding='utf8') as f: json.dump(m,f,indent=2,sort_keys=True)
        print(json.dumps({'manifest_sha256':digest_plan(m),'packages':m['packages']},indent=2))
    else: print(json.dumps(rebuild(json.loads(Path(a.manifest).read_text(encoding='utf8')),a.wheel_source,a.base_python,a.destination,a.approve),indent=2))
if __name__=='__main__': main()
