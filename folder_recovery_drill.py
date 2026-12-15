"""Repeat the data-only folder recovery drill against the pinned Merge 001 archive."""
import argparse, json, platform, tempfile, zipfile
from pathlib import Path
from bootstrap import inspect_archive, sha, BootstrapError
from folder_checkpoint import capture
from project_memory import compare
from continuity_package import prepare, build, encoded
from recovery_stage import stage, check_stage


def drill(source, expected):
    if not __debug__: raise BootstrapError("drill requires assertions enabled; do not use python -O")
    reference=inspect_archive(source,expected)
    missing=['AutoClicker/CavemanClicker.cs','helper/clicker_bridge.py']
    changed='START-HERE.md'; extra='DRILL-EXTRA.txt'
    if not set(missing+[changed]) <= {x['path'] for x in reference['inventory']}:
        raise BootstrapError('expected Merge 001 inputs not present')
    with tempfile.TemporaryDirectory() as d:
        d=Path(d); root=d/'project'; root.mkdir()
        # Use the exact validated archive bytes and create only regular files in a new directory.
        raw=Path(source).read_bytes()
        if sha(raw)!=expected: raise BootstrapError('source changed')
        import io
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for entry in reference['inventory']:
                from folder_checkpoint import safe_path
                safe_path(entry['path']); p=root.joinpath(*entry['path'].split('/')); p.parent.mkdir(parents=True,exist_ok=True)
                with p.open('xb') as f: f.write(z.read(entry['path']))
        original=d/'original.zip'; baseline=capture(root,original)
        pre=compare(reference,baseline['bootstrap']); assert not (pre['added'] or pre['absent_in_later_input'] or pre['changed'])
        for name in missing: (root/name).unlink()
        with (root/changed).open('ab') as f: f.write(b'\nDisposable drill annotation.\n')
        (root/extra).write_bytes(b'Disposable drill addition.\n')
        damaged=d/'damaged.zip'; current=capture(root,damaged); diff=compare(baseline['bootstrap'],current['bootstrap'])
        assert sorted(diff['absent_in_later_input'])==sorted(missing) and diff['changed']==[changed] and diff['added']==[extra]
        args=((damaged,current['archive_sha256']),[(original,baseline['archive_sha256'])],{p:0 for p in missing})
        plan,_=prepare(*args); approved=sha(encoded(plan)); package=d/'recovery.zip'; package_result=build(*args,approved,package)
        recovered=d/'restored'; receipt=stage(package,approved,package_result['package_sha256'],recovered)
        result=check_stage(recovered,plan); assert result['matches']
        for name in missing: assert sha((recovered/name).read_bytes())==next(e['sha256'] for e in reference['inventory'] if e['path']==name)
        for name in [changed,extra]: assert (recovered/name).read_bytes()==(root/name).read_bytes()
        assert sha(Path(source).read_bytes())==expected
        assert sha(original.read_bytes())==baseline['archive_sha256'] and sha(damaged.read_bytes())==current['archive_sha256']
        return {'schema':'perennial.folder_recovery_drill.v1','platform':platform.platform(),'python':platform.python_version(),'donor_sha256':expected,'baseline_capture_sha256':baseline['archive_sha256'],'damaged_capture_sha256':current['archive_sha256'],'baseline_matches_all_reference_files':True,'reference_files':len(reference['inventory']),'missing_restored':missing,'changed_preserved':changed,'extra_preserved':extra,'verified_stage':result,'receipt':receipt,'inputs_unchanged':True,'execution_performed':False,'functional_recovery_verified':False,'approval':'fixed disposable data-only drill; not live owner approval','rollback':'all generated directories discarded at exit; original archive unchanged','limitations':'No environment rebuild, native Windows, executable or live integration test.'}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('source'); p.add_argument('--expected-sha256',required=True); a=p.parse_args(); print(json.dumps(drill(a.source,a.expected_sha256),indent=2))
