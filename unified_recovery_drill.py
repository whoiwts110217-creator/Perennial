"""Fixed Life Bringer 0.23 archive drill. Linux network namespace; not a filesystem sandbox."""
import argparse, json, shutil, subprocess, sys, tempfile, zipfile, re, os
from pathlib import Path
from bootstrap import sha,inspect_archive
from folder_checkpoint import capture
from python_environment import run
from project_bootstrap import create, review, restore, inspect_bundle, digest_plan
from recovery_stage import check_stage
TRUSTED='c4c27d851d69155a72f71bb634a61b2029c2f599ff7dc9c65d4e0b8376f122e6'
MISSING=['life-bringer/life.py','life-bringer/durable.py','life-bringer/telemetry.py']
TESTS=['test_life','test_durable','test_telemetry']

def drill(archive,evidence):
    archive=Path(archive).resolve(); evidence=Path(evidence).resolve()
    report=inspect_archive(archive,TRUSTED)
    if not __debug__: raise RuntimeError('assertions required')
    with tempfile.TemporaryDirectory(prefix='perennial-unified-') as d:
        root=Path(d); source=root/'original'; source.mkdir(); wheels=root/'wheels'; wheels.mkdir(); env=root/'baseline'
        with zipfile.ZipFile(archive) as z: z.extractall(source) # known exact archive checked above
        run(sys.executable,['-m','venv',str(env)],root)
        py=env/'bin/python'; lock={'schema':'perennial.wheel_lock.v1','wheels':[]}
        def tests(interpreter,folder,label):
            result=subprocess.run([str(interpreter),'-s','-B','-m','unittest','-v',*TESTS],cwd=folder/'life-bringer',capture_output=True,text=True,timeout=60,env={'PATH':'/usr/bin:/bin','HOME':str(root),'LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'})
            log=result.stdout+result.stderr; (evidence/f'v0.17-{label}-life-tests.txt').write_text(log,encoding='utf8')
            match=re.search(r'Ran (\d+) tests?',log)
            assert result.returncode==0 and match and re.search(r'^OK$',log,re.M),log
            return int(match.group(1))
        before=tests(py,source,'baseline'); baseline=capture(source,root/'baseline.zip')
        bundle=root/'bootstrap'; cap=create(source,py,lock,wheels,bundle); digest=cap['manifest_sha256']
        for p in MISSING: (source/p).unlink()
        damaged=root/'damaged.zip'; capture(source,damaged)
        shutil.rmtree(source); shutil.rmtree(env); shutil.rmtree(wheels)
        assert not source.exists() and not env.exists()
        plan=review(bundle,digest,damaged,MISSING); dest=root/'restored'; receipt=restore(bundle,digest,damaged,plan,digest_plan(plan),sys.executable,dest)
        restored=dest/'project'; after=tests(dest/'environment/venv/bin/python',restored,'recovered')
        actual=check_stage(restored,plan['file_plan']); assert actual['matches'] and before==after and not (dest/'INCOMPLETE').exists()
        _,original=inspect_bundle(bundle,digest)
        expected={i['path']:i['sha256'] for i in report['inventory']}
        assert expected=={i['path']:i['sha256'] for i in original['inventory']}
        assert expected=={i['path']:i['sha256'] for i in plan['file_plan']['files']}
        assert sha(archive.read_bytes())==TRUSTED
        result={'original_archive_sha256':TRUSTED,'source_files':len(expected),'deleted_modules':MISSING,'original_folder_deleted':True,'original_venv_deleted':True,'external_wheel_folder_deleted':True,'all_original_file_bytes_match':True,'original_archive_unchanged':True,'baseline_test_count':before,'recovered_test_count':after,'test_modules':TESTS,'stage_after_tests':actual,'capture':cap,'receipt':receipt,'scope':'selected Life Bringer standard-library functionality, not full app or optional vault dependencies','isolation':'Linux user/network namespace, loopback only; not filesystem isolation'}
        (evidence/'v0.17-unified-drill.json').write_text(json.dumps(result,indent=2,sort_keys=True),encoding='utf8'); print(json.dumps(result,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('archive'); p.add_argument('evidence'); p.add_argument('--confirm-known-source-execution',action='store_true',required=True); a=p.parse_args(); drill(a.archive,a.evidence)
