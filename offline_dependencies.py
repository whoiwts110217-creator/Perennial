"""Review and stage explicitly pinned pure-Python wheels; never install or execute them."""
import argparse, hashlib, json, os, re, shutil, stat
from pathlib import Path
from bootstrap import BootstrapError

MAX_WHEEL = 32 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
NAME = re.compile(r'[A-Za-z0-9_]+-[0-9][A-Za-z0-9_.!+]*-py3-none-any\.whl\Z', re.ASCII)
DIGEST = re.compile(r'[0-9a-f]{64}\Z')

def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')

def digest_plan(plan):
    return hashlib.sha256(_json(plan)).hexdigest()

def _snapshot(lock, source):
    if not isinstance(lock, dict) or set(lock) != {'schema','wheels'} or lock['schema'] != 'perennial.wheel_lock.v1':
        raise BootstrapError('unsupported lock schema')
    wheels=lock['wheels']; source=Path(source)
    if not isinstance(wheels,list) or not 1 <= len(wheels) <= 100 or not source.is_dir() or source.is_symlink():
        raise BootstrapError('invalid wheel inventory or source')
    records=[]; data={}; names=set(); total=0
    for entry in wheels:
        if not isinstance(entry,dict) or set(entry)!={'filename','sha256'}: raise BootstrapError('invalid wheel entry')
        name, expected=entry['filename'],entry['sha256']
        if not isinstance(name,str) or not NAME.fullmatch(name) or not isinstance(expected,str) or not DIGEST.fullmatch(expected):
            raise BootstrapError('only explicitly hashed universal py3 wheels supported')
        project=re.sub(r'[-_.]+','-',name.split('-')[0]).lower()
        if project in names: raise BootstrapError('duplicate distribution')
        names.add(project); p=source/name
        if not p.exists() or not stat.S_ISREG(p.lstat().st_mode): raise BootstrapError('missing or nonregular wheel: '+name)
        with p.open('rb') as f: raw=f.read(MAX_WHEEL+1)
        total+=len(raw)
        if len(raw)>MAX_WHEEL or total>MAX_TOTAL or hashlib.sha256(raw).hexdigest()!=expected:
            raise BootstrapError('wheel integrity or size failure: '+name)
        records.append({'filename':name,'sha256':expected,'bytes':len(raw)}); data[name]=raw
    plan={'schema':'perennial.offline_wheel_plan.v1','wheels':sorted(records,key=lambda r:r['filename']), 'installation_authorized':False,'dependency_resolution_verified':False}
    return plan,data

def plan_wheels(lock,source): return _snapshot(lock,source)[0]

def stage_wheels(lock,source,approved_digest,destination):
    plan,data=_snapshot(lock,source)
    if not isinstance(approved_digest,str) or digest_plan(plan)!=approved_digest: raise BootstrapError('approved plan mismatch')
    dest=Path(destination); dest.mkdir(mode=0o700,parents=False,exist_ok=False)
    try:
        for name,raw in data.items():
            with (dest/name).open('xb') as f: f.write(raw)
        with (dest/'requirements.lock').open('x',encoding='ascii') as f:
            for rec in plan['wheels']:
                # Relative local paths: install only from this directory, if separately authorized.
                f.write('./'+rec['filename']+' --hash=sha256:'+rec['sha256']+'\n')
        with (dest/'plan.json').open('xb') as f: f.write(_json(plan)+b'\n')
    except BaseException:
        shutil.rmtree(dest); raise
    return {'plan_sha256':approved_digest,'wheels':len(data),'installed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('lock'); p.add_argument('source'); p.add_argument('--destination'); p.add_argument('--approved-plan-sha256'); a=p.parse_args()
    with open(a.lock,encoding='utf8') as f: lock=json.load(f)
    if a.destination:
        if not a.approved_plan_sha256: p.error('reviewed plan digest required')
        print(json.dumps(stage_wheels(lock,a.source,a.approved_plan_sha256,a.destination),indent=2))
    else:
        plan=plan_wheels(lock,a.source); print(json.dumps({'plan':plan,'plan_sha256':digest_plan(plan)},indent=2))
if __name__=='__main__': main()
