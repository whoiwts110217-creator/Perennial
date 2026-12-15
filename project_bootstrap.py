"""Unified copy-only Python project bootstrap. Trusted private paths; no automatic project execution."""
import argparse, json, os, re, stat, zipfile
from pathlib import Path
from bootstrap import BootstrapError, inspect_archive, sha
from folder_checkpoint import capture as capture_folder, chain, safe_path, checked_stat
from python_environment import capture as capture_env, rebuild, wheel_plan, match_wheels
from offline_dependencies import stage_wheels, digest_plan
from continuity_package import prepare, build
from recovery_stage import stage, check_stage

LIMIT=8*1024*1024

def put(path,value):
    with path.open('x',encoding='utf8') as f: json.dump(value,f,sort_keys=True,indent=2)

def get(path):
    if not stat.S_ISREG(checked_stat(path).st_mode): raise BootstrapError('expected regular manifest')
    with path.open('rb') as f: raw=f.read(LIMIT+1)
    if len(raw)>LIMIT: raise BootstrapError('manifest too large')
    return json.loads(raw)

def new_path(path,*inputs):
    p=Path(os.path.abspath(path)); chain(p.parent)
    for item in inputs:
        i=Path(os.path.abspath(item))
        if p.is_relative_to(i) or i.is_relative_to(p): raise BootstrapError('output overlaps input')
    if os.path.lexists(p): raise FileExistsError(str(p))
    return p

def create(source,py,lock,wheels,destination):
    dest=new_path(destination,source,wheels,py); dest.mkdir(mode=0o700)
    marker=dest/'INCOMPLETE'; marker.touch(exist_ok=False)
    env=capture_env(py,lock,wheels)
    report=capture_folder(source,dest/'source.zip')
    plan=wheel_plan(lock,wheels)
    if digest_plan(plan)!=env['wheel_plan_sha256']: raise BootstrapError('wheel plan changed')
    if plan['wheels']: stage_wheels(lock,wheels,digest_plan(plan),dest/'wheels')
    else: (dest/'wheels').mkdir(mode=0o700)
    if capture_env(py,lock,wheels)!=env: raise BootstrapError('environment changed')
    manifest={'schema':'perennial.project_bootstrap.v1','source_sha256':report['archive_sha256'], 'directories':report['directories'],'environment':env,'execution_authorized':False}
    put(dest/'manifest.json',manifest)
    digest=digest_plan(manifest); inspect_bundle(dest,digest,allow_incomplete=True)
    marker.unlink()
    return {'manifest_sha256':digest,'source_files':report['files'],'wheel_count':len(plan['wheels']),'execution_authorized':False}

def inspect_bundle(bundle,approved,*,allow_incomplete=False):
    root=Path(os.path.abspath(bundle)); chain(root); chain(root/'wheels')
    if os.path.lexists(root/'INCOMPLETE') and not allow_incomplete: raise BootstrapError('incomplete bootstrap')
    m=get(root/'manifest.json')
    if digest_plan(m)!=approved or set(m)!={'schema','source_sha256','directories','environment','execution_authorized'} or m['schema']!='perennial.project_bootstrap.v1' or m['execution_authorized'] is not False: raise BootstrapError('bootstrap identity mismatch')
    if not stat.S_ISREG(checked_stat(root/'source.zip').st_mode): raise BootstrapError('nonregular archive')
    report=inspect_archive(root/'source.zip',m['source_sha256'])
    with zipfile.ZipFile(root/'source.zip') as z: dirs=sorted(i.filename.rstrip('/') for i in z.infolist() if i.is_dir())
    if dirs!=m['directories']: raise BootstrapError('directory inventory mismatch')
    for p in dirs+[i['path'] for i in report['inventory']]: safe_path(p)
    env=m['environment']; plan=wheel_plan(env['wheel_lock'],root/'wheels')
    if digest_plan(plan)!=env['wheel_plan_sha256']: raise BootstrapError('wheel digest mismatch')
    match_wheels(env['packages'],plan)
    return m,report

def review(bundle,approved,damaged,selections):
    m,_=inspect_bundle(bundle,approved); root=Path(bundle).absolute()
    base_report=inspect_archive(damaged); base=(damaged,base_report['archive_sha256']); donors=[(root/'source.zip',m['source_sha256'])]
    if not isinstance(selections,list) or len(set(selections))!=len(selections): raise BootstrapError('unique explicit missing paths required')
    # An unchanged source uses the same archive digest and must not be a duplicate donor.
    if base[1]==m['source_sha256']:
        if selections: raise BootstrapError('nothing missing from identical archive')
        donors=[]
    plan,_=prepare(base,donors,{p:0 for p in selections})
    for i in plan['files']: safe_path(i['path'])
    # Preserve current files; explicitly report changed and absent paths relative to checkpoint.
    _,ref=inspect_bundle(bundle,approved)
    old={i['path']:i['sha256'] for i in ref['inventory']}; now={i['path']:i['sha256'] for i in base_report['inventory']}
    result={'schema':'perennial.project_recovery_review.v1','bootstrap_sha256':approved,'damaged_sha256':base[1], 'selected':sorted(selections),'file_plan':plan,'file_plan_sha256':digest_plan(plan),'environment_sha256':digest_plan(m['environment']),'changed_preserved':sorted(k for k in old.keys()&now.keys() if old[k]!=now[k]),'extra_preserved':sorted(now.keys()-old.keys()),'missing_unselected':sorted(old.keys()-now.keys()-set(selections)),'execution_authorized':False}
    return result

def restore(bundle,approved,damaged,reviewed,approved_review,base_python,destination):
    if digest_plan(reviewed)!=approved_review: raise BootstrapError('review approval mismatch')
    m,_=inspect_bundle(bundle,approved); root=Path(bundle).absolute()
    if review(bundle,approved,damaged,reviewed['selected'])!=reviewed: raise BootstrapError('stale recovery review')
    dest=new_path(destination,root,damaged,base_python); dest.mkdir(mode=0o700)
    marker=dest/'INCOMPLETE'; marker.touch(exist_ok=False)
    put(dest/'review.json',reviewed)
    base=(damaged,reviewed['damaged_sha256']); donors=[] if base[1]==m['source_sha256'] else [(root/'source.zip',m['source_sha256'])]
    receipt=build(base,donors,{p:0 for p in reviewed['selected']},reviewed['file_plan_sha256'],dest/'recovery.zip')
    src=stage(dest/'recovery.zip',receipt['plan_sha256'],receipt['package_sha256'],dest/'project')
    env=rebuild(m['environment'],root/'wheels',base_python,dest/'environment',reviewed['environment_sha256'])
    if not check_stage(dest/'project',reviewed['file_plan'])['matches']: raise BootstrapError('staged project changed')
    inspect_bundle(bundle,approved)
    if inspect_archive(damaged)['archive_sha256']!=base[1]: raise BootstrapError('damaged archive changed')
    result={'schema':'perennial.project_recovery_receipt.v1','bootstrap_sha256':approved,'review_sha256':approved_review,'source':src,'environment':env,'missing_unselected':reviewed['missing_unselected'],'changed_preserved':reviewed['changed_preserved'],'extra_preserved':reviewed['extra_preserved'],'empty_directories_restored':False,'project_functionality_verified':False,'execution_authorized':False,'rollback':'Keep originals; discard only the new recovery directory after review.'}
    put(dest/'receipt.json',result); marker.unlink(); return result

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('capture'); c.add_argument('source'); c.add_argument('python'); c.add_argument('lock'); c.add_argument('wheels'); c.add_argument('output'); c.add_argument('--confirm-trusted-inputs',action='store_true',required=True)
    r=sub.add_parser('review'); r.add_argument('bundle'); r.add_argument('bootstrap_sha256'); r.add_argument('damaged'); r.add_argument('output'); r.add_argument('--select',action='append',default=[])
    s=sub.add_parser('restore'); s.add_argument('bundle'); s.add_argument('bootstrap_sha256'); s.add_argument('damaged'); s.add_argument('review'); s.add_argument('base_python'); s.add_argument('output'); s.add_argument('--approve',required=True); s.add_argument('--confirm-trusted-execution',action='store_true',required=True)
    a=p.parse_args()
    if a.cmd=='capture': result=create(a.source,a.python,get(Path(a.lock)),a.wheels,a.output)
    elif a.cmd=='review':
        result=review(a.bundle,a.bootstrap_sha256,a.damaged,a.select); put(Path(a.output),result); result={'review_sha256':digest_plan(result)}
    else: result=restore(a.bundle,a.bootstrap_sha256,a.damaged,get(Path(a.review)),a.approve,a.base_python,a.output)
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=='__main__': main()
