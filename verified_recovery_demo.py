"""Known Life Bringer 0.4.0 drill only. Explicit opt-in required for test execution.
Linux user/network namespace with loopback only; NOT filesystem isolation.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path
from bootstrap import sha
from continuity_package import prepare, build, encoded
from recovery_stage import stage, check_stage
TRUSTED = 'bc10b9c64d130c222cf15cb49436c66052512280b37f597e9ac2086f76f00560'
MISSING = ['life-bringer/local_api.py','life-bringer/leased.py','life-bringer/telemetry.py']
def drill(source, evidence):
    source=Path(source).resolve(); evidence=Path(evidence).resolve()
    if sha(source.read_bytes())!=TRUSTED: raise ValueError('not the reviewed Life Bringer archive')
    if not shutil.which('unshare') or not shutil.which('ip'): raise RuntimeError('Linux namespace tools required; no fallback')
    with tempfile.TemporaryDirectory(prefix='perennial-drill-') as t:
        p=Path(t); damaged=p/'damaged.zip'; package=p/'package.zip'; dest=p/'recovered'; venv=p/'venv'; home=p/'home'; home.mkdir()
        with zipfile.ZipFile(source) as original,zipfile.ZipFile(damaged,'w') as out:
            originals={i.filename:original.read(i) for i in original.infolist() if not i.is_dir()}
            for path,data in originals.items():
                if path not in MISSING: out.writestr(path,data)
        assert all(k in originals for k in MISSING)
        base=(damaged,sha(damaged.read_bytes())); donors=[(source,TRUSTED)]; selections={k:0 for k in MISSING}
        plan,_=prepare(base,donors,selections); digest=sha(encoded(plan)); receipt=build(base,donors,selections,digest,package)
        staged=stage(package,digest,receipt['package_sha256'],dest)
        assert all((dest/k).read_bytes()==v for k,v in originals.items())
        subprocess.run([sys.executable,'-m','venv','--without-pip',str(venv)],check=True,timeout=30)
        # Only this fixed, hash-reviewed archive is executed. No archive-provided command is used.
        env={'PATH':'/usr/bin:/bin:/usr/sbin:/sbin','HOME':str(home),'TMPDIR':str(p),'PYTHONDONTWRITEBYTECODE':'1','LANG':'C.UTF-8'}
        cmd=['unshare','-Urn','sh','-ec','ip link set lo up; ip -o link show; test "$(ip -o link show | wc -l)" -eq 1; exec "$@"','sh',str(venv/'bin/python'),'-s','-B','-m','unittest','discover','-v']
        proc=subprocess.run(cmd,cwd=dest/'life-bringer',env=env,capture_output=True,text=True,timeout=60)
        log=proc.stdout+proc.stderr
        with (evidence/'v0.13-life-bringer-tests.txt').open('x') as f: f.write(log)
        match=re.search(r'Ran (\d+) tests?',log); count=int(match.group(1)) if match else 0
        after=check_stage(dest,plan)
        result={'source_sha256':TRUSTED,'missing_source_files':MISSING,'original_files':len(originals),'recovery':receipt,'staging':staged,'all_original_bytes_match':True,'runtime':sys.version.split()[0],'fresh_venv_without_pip':True,'network_isolation':'Linux user/network namespace; only loopback enabled; not filesystem isolation','test_returncode':proc.returncode,'tests_run':count,'tests_passed':proc.returncode==0 and count==54 and bool(re.search(r'^OK$',log,re.M)),'stage_after_tests':after,'original_archive_unchanged':sha(source.read_bytes())==TRUSTED}
        with (evidence/'v0.13-recovery-drill.json').open('x') as f: json.dump(result,f,indent=2)
        print(json.dumps(result,indent=2)); return result
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('archive'); p.add_argument('--evidence',required=True); p.add_argument('--confirm-known-source-tests',action='store_true'); a=p.parse_args()
    if not a.confirm_known_source_tests: p.error('explicit test execution consent required')
    r=drill(a.archive,a.evidence); sys.exit(0 if r['tests_passed'] and r['stage_after_tests']['matches'] and r['original_archive_unchanged'] else 1)
