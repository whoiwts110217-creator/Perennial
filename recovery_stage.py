"""Stage a reviewed continuity package in a new directory; never execute it."""
import argparse, io, json, os, shutil, stat, tempfile, zipfile
from pathlib import Path
from bootstrap import BootstrapError, MAX_TOTAL, MAX_FILE, sha, canonical
from continuity_package import verify
MAX_PACKAGE = MAX_TOTAL + 16 * 1024 * 1024

def check_stage(destination, plan):
    """Read-only check in a trusted, exclusive directory against a verified plan."""
    destination = Path(destination)
    if destination.is_symlink() or not destination.is_dir():
        raise BootstrapError('invalid stage directory')
    expected = {i['path']:i for i in plan['files']}
    seen, bad = set(), []
    for root, dirs, files in os.walk(destination, followlinks=False):
        for name in dirs + files:
            p = Path(root)/name; rel = p.relative_to(destination).as_posix()
            mode = p.lstat().st_mode
            if stat.S_ISLNK(mode) or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                bad.append(rel); continue
            if stat.S_ISDIR(mode): continue
            seen.add(rel)
            if rel not in expected or p.stat().st_size != expected[rel]['bytes']:
                bad.append(rel); continue
            with p.open('rb') as f: data = f.read(MAX_FILE+1)
            if sha(data) != expected[rel]['sha256']: bad.append(rel)
    missing = sorted(set(expected)-seen)
    return {'matches':not bad and not missing,'missing':missing,'unexpected_or_changed':sorted(bad),'observed_files':len(seen)}

def stage(package, plan_digest, package_digest, destination):
    """Require trusted digests and a trusted exclusive destination parent."""
    for digest in (plan_digest, package_digest):
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
            raise BootstrapError('trusted lowercase SHA-256 required')
    with open(package,'rb') as f: raw=f.read(MAX_PACKAGE+1)
    if len(raw)>MAX_PACKAGE or sha(raw)!=package_digest:
        raise BootstrapError('package digest mismatch or size limit')
    with tempfile.TemporaryDirectory() as tmp:
        snapshot=Path(tmp)/'snapshot.zip'; snapshot.write_bytes(raw)
        plan=verify(snapshot,plan_digest)
    if plan.get('schema')!='perennial.recovery_plan.v1' or plan.get('execution_authorized') is not False:
        raise BootstrapError('unsupported plan')
    destination=Path(destination)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for info in z.infolist():
            if stat.S_IFMT(info.external_attr >> 16) not in (0,stat.S_IFREG) or info.is_dir() or info.flag_bits & 1:
                raise BootstrapError('non-regular package entry')
        for item in plan['files']:
            p=item['path']
            if canonical(p)!=p or any(c in p for c in '<>"|?*') or item['bytes']>MAX_FILE:
                raise BootstrapError('unsupported stage path or size')
        destination.mkdir(mode=0o700,parents=False,exist_ok=False)
        try:
            for item in plan['files']:
                target=destination.joinpath(*item['path'].split('/'))
                target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                data=z.read('project/'+item['path'])
                if len(data)!=item['bytes'] or sha(data)!=item['sha256']: raise BootstrapError('entry integrity failure')
                with target.open('xb') as f: f.write(data)
                target.chmod(0o600)
            if not check_stage(destination,plan)['matches']: raise BootstrapError('staged content mismatch')
        except BaseException:
            shutil.rmtree(destination); raise
    return {'schema':'perennial.stage.v1','plan_sha256':plan_digest,'package_sha256':package_digest,'files':len(plan['files']),'matches':True,'executed':False,'installed_dependencies':False}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('package'); p.add_argument('--plan-sha256',required=True); p.add_argument('--package-sha256',required=True); p.add_argument('--destination',required=True)
    a=p.parse_args(); print(json.dumps(stage(a.package,a.plan_sha256,a.package_sha256,a.destination),indent=2))
if __name__=='__main__': main()
