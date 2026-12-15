"""Build review-only continuity ZIPs from explicitly selected historical files.
No source is extracted, installed, executed, or overwritten. The owner supplies
trusted archive hashes and explicitly confirms the proposed plan hash.
"""
import argparse
import io
import json
import unicodedata
import zipfile
from pathlib import Path
from bootstrap import inspect_archive, canonical, sha, MAX_ARCHIVE, MAX_TOTAL, MAX_ENTRIES, BootstrapError
from project_memory import relative_inventory


def encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')


def load(path, digest, strip_root):
    # Validate exactly the bytes later used for recovery, not a reopened pathname.
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise BootstrapError('a trusted lowercase SHA-256 is required for each archive')
    with open(path, 'rb') as f:
        data = f.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE or sha(data) != digest:
        raise BootstrapError('archive digest mismatch or size limit exceeded')
    # The existing inspector expects a path. Use an immutable in-memory adapter
    # via a private temporary file, never a user-controlled extraction path.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / 'snapshot.zip'
        snapshot.write_bytes(data)
        report = inspect_archive(snapshot, digest)
    return data, report, relative_inventory(report, strip_root)


def validate_paths(paths):
    keys = set()
    for path in paths:
        key = unicodedata.normalize('NFC', canonical(path)).casefold()
        if key in keys:
            raise BootstrapError('case or Unicode path collision across archives')
        keys.add(key)
    for key in keys:
        parts = key.split('/')
        if any('/'.join(parts[:i]) in keys for i in range(1, len(parts))):
            raise BootstrapError('file/directory collision across archives')


def prepare(base, donors, selections, strip_root=False):
    """base/donors are (path, trusted hash); selections maps path to donor index."""
    if len(donors) > 4 or not isinstance(selections, dict) or len(selections) > MAX_ENTRIES:
        raise BootstrapError('donor or selection limit exceeded')
    snapshots = [load(*spec, strip_root) for spec in [base, *donors]]
    hashes = [s[1]['archive_sha256'] for s in snapshots]
    if len(set(hashes)) != len(hashes):
        raise BootstrapError('duplicate archive input')
    base_files = snapshots[0][2]
    candidates = {}
    for index, (_, _, entries) in enumerate(snapshots[1:]):
        for path, entry in entries.items():
            if path not in base_files:
                candidates.setdefault(path, []).append({'donor': index, 'sha256': entry['sha256'], 'bytes': entry['bytes']})
    selected = {path: (0, entry) for path, entry in base_files.items()}
    for path, index in selections.items():
        if type(index) is not int or not 0 <= index < len(donors) or path in base_files or path not in snapshots[index+1][2]:
            raise BootstrapError('invalid recovery selection; replacement forbidden')
        selected[path] = (index+1, snapshots[index+1][2][path])
    validate_paths(selected)
    if len(selected) > MAX_ENTRIES or sum(e['bytes'] for _,e in selected.values()) > MAX_TOTAL:
        raise BootstrapError('combined package limit exceeded')
    plan = {'schema':'perennial.recovery_plan.v1', 'archive_sha256':hashes, 'root_stripped':strip_root,
            'candidates':candidates, 'selections':selections, 'files':[{'path':p,'source_archive':i,'source_path':e['path'],'sha256':e['sha256'],'bytes':e['bytes']} for p,(i,e) in sorted(selected.items())],
            'unselected_missing_paths':sorted(candidates.keys()-selections.keys()), 'execution_authorized':False,
            'note':'Absence is not proof of loss; differing historical candidates need owner selection. Source history and approval must be independently trusted.'}
    return plan, snapshots


def build(base, donors, selections, approved_plan_sha256, output, strip_root=False):
    plan, snapshots = prepare(base, donors, selections, strip_root)
    digest = sha(encoded(plan))
    if approved_plan_sha256 != digest:
        raise BootstrapError('reviewed plan hash mismatch')
    output = Path(output)
    created = False
    try:
        with output.open('xb') as f:
            created = True
            with zipfile.ZipFile(f, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
                from contextlib import ExitStack
                with ExitStack() as stack:
                    sources = [stack.enter_context(zipfile.ZipFile(io.BytesIO(s[0]))) for s in snapshots]
                    for item in plan['files']:
                        data = sources[item['source_archive']].read(item['source_path'])
                        if len(data) != item['bytes'] or sha(data) != item['sha256']:
                            raise BootstrapError('source file integrity mismatch')
                        bundle.writestr('project/'+item['path'], data)
                bundle.writestr('CONTINUITY-MANIFEST.json', encoded({'plan':plan,'plan_sha256':digest,'source_archives_embedded':False,'test_execution_verified':False}))
        verify(output, digest)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise
    return {'plan_sha256':digest,'package_sha256':sha(output.read_bytes()),'files':len(plan['files'])}


def verify(path, trusted_plan_sha256):
    # Verify content without extraction; the plan hash must come from a trusted review.
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        if len(names) > MAX_ENTRIES+1 or len(names) != len(set(names)) or sum(i.file_size for i in infos) > MAX_TOTAL+16*1024*1024:
            raise BootstrapError('invalid package inventory or size')
        manifest = json.loads(z.read('CONTINUITY-MANIFEST.json'))
        plan = manifest['plan']
        if sha(encoded(plan)) != trusted_plan_sha256 or manifest['plan_sha256'] != trusted_plan_sha256:
            raise BootstrapError('package plan integrity mismatch')
        validate_paths([i['path'] for i in plan['files']])
        expected = {'CONTINUITY-MANIFEST.json', *('project/'+i['path'] for i in plan['files'])}
        if set(names) != expected:
            raise BootstrapError('unexpected or missing package file')
        for item in plan['files']:
            data = z.read('project/'+item['path'])
            if len(data) != item['bytes'] or sha(data) != item['sha256']:
                raise BootstrapError('package file integrity mismatch')
    return plan


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['plan','build','verify']); p.add_argument('--spec'); p.add_argument('--output'); p.add_argument('--approved-plan-sha256'); p.add_argument('--package')
    args = p.parse_args()
    if args.command == 'verify':
        print(json.dumps(verify(args.package,args.approved_plan_sha256),indent=2)); return
    spec = json.loads(Path(args.spec).read_text(encoding='utf-8'))
    inputs = (spec['base'],spec.get('donors',[]),spec.get('selections',{}))
    strip = spec.get('strip_root',False)
    if args.command == 'plan':
        plan,_ = prepare(*inputs,strip_root=strip)
        result={'plan_sha256':sha(encoded(plan)),'plan':plan}
        if args.output:
            with Path(args.output).open('x',encoding='utf-8') as f: json.dump(result,f,indent=2)
        else: print(json.dumps(result,indent=2))
    else: print(json.dumps(build(*inputs,args.approved_plan_sha256,args.output,strip_root=strip)))

if __name__ == '__main__': main()
