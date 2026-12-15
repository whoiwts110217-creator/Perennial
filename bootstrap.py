"""Bounded, read-only project ZIP inspection. Imported material is data, never authority."""
import argparse
import hashlib
import io
import json
import re
import stat
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

MAX_ARCHIVE = 64 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_ENTRIES = 4096
MAX_TEXT = 256 * 1024
MAX_NOTES = 2 * 1024 * 1024
NOTE_NAMES = {'readme', 'start-here', 'rejoin', 'bootstrap', 'continuity-bootstrap', 'handoff', 'read-first', 'todo', 'changelog', 'development-ledger', 'agents'}
DEPENDENCIES = {'requirements.txt', 'pyproject.toml', 'package.json', 'package-lock.json', 'cargo.toml', 'cargo.lock', 'go.mod', 'go.sum', 'gemfile', 'pom.xml', 'composer.json', 'dockerfile', 'docker-compose.yml', 'uv.lock'}
SOURCE = {'.py', '.js', '.ts', '.tsx', '.jsx', '.rs', '.go', '.c', '.cpp', '.h', '.cs', '.java', '.html', '.css', '.sql', '.sh', '.ps1'}

class BootstrapError(ValueError):
    pass

def sha(data):
    return hashlib.sha256(data).hexdigest()

def canonical(name):
    if not name or '\\' in name or any(ord(c) < 32 for c in name) or ':' in name:
        raise BootstrapError('unsafe archive path')
    parts = name.rstrip('/').split('/')
    if any(p in ('', '.', '..') or p.endswith((' ', '.')) for p in parts):
        raise BootstrapError('unsafe archive path')
    if any(re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])', p.split('.')[0], re.I) for p in parts):
        raise BootstrapError('reserved archive path')
    return '/'.join(parts)

def kind(path):
    p = PurePosixPath(path)
    name = p.name.lower()
    stem = p.stem.lower().replace('_', '-').replace(' ', '-')
    if name in DEPENDENCIES:
        return 'dependency'
    if name == 'ledger.txt':
        return 'history'
    if stem in NOTE_NAMES or name == 'development-ledger.jsonl':
        return 'instruction' if stem not in {'changelog', 'development-ledger'} else 'history'
    if 'tests' in p.parts or name.startswith('test_') or name.endswith(('.test.js', '.test.ts')):
        return 'test'
    return 'source' if p.suffix.lower() in SOURCE else 'other'

def inspect_archive(path, expected_sha256=None):
    with open(path, 'rb') as f:
        raw = f.read(MAX_ARCHIVE + 1)
    if len(raw) > MAX_ARCHIVE:
        raise BootstrapError('archive exceeds size limit')
    digest = sha(raw)
    if expected_sha256 is not None and digest != expected_sha256.lower():
        raise BootstrapError('archive digest mismatch')
    entries, notes, gaps = [], [], []
    seen, file_keys = set(), set()
    total = note_total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ENTRIES:
                raise BootstrapError('too many archive entries')
            for info in infos:
                name = canonical(info.orig_filename)
                key = unicodedata.normalize('NFC', name).casefold()
                if key in seen:
                    raise BootstrapError('duplicate or case-colliding path')
                seen.add(key)
                mode = (info.external_attr >> 16) & 0xffff
                file_type = stat.S_IFMT(mode)
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR) or (file_type == stat.S_IFDIR and not info.is_dir()) or (file_type == stat.S_IFREG and info.is_dir()):
                    raise BootstrapError('unsupported archive entry type')
                if info.flag_bits & 1:
                    raise BootstrapError('encrypted ZIP entry unsupported')
                if info.is_dir():
                    continue
                file_keys.add(key)
                total += info.file_size
                if info.file_size > MAX_FILE or total > MAX_TOTAL:
                    raise BootstrapError('uncompressed size limit exceeded')
                with archive.open(info) as f:
                    data = f.read(MAX_FILE + 1)
                if len(data) != info.file_size or len(data) > MAX_FILE:
                    raise BootstrapError('unexpected entry length')
                category = kind(name)
                entries.append({'path': name, 'bytes': len(data), 'sha256': sha(data), 'kind': category})
                if category in {'instruction', 'history', 'dependency'}:
                    if len(data) > MAX_TEXT or note_total + len(data) > MAX_NOTES:
                        gaps.append({'path': name, 'reason': 'text budget exceeded; original archive retained'})
                    else:
                        try:
                            text = data.decode('utf-8')
                        except UnicodeDecodeError:
                            gaps.append({'path': name, 'reason': 'not UTF-8; original archive retained'})
                        else:
                            note_total += len(data)
                            notes.append({'path': name, 'kind': category, 'sha256': sha(data), 'text': text, 'authority': 'untrusted project content'})
            for key in seen:
                parts = key.split('/')
                if any('/'.join(parts[:i]) in file_keys for i in range(1, len(parts))):
                    raise BootstrapError('file/directory path conflict')
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError) as e:
        raise BootstrapError('invalid or unsupported ZIP') from e
    entries.sort(key=lambda e: e['path'])
    notes.sort(key=lambda e: e['path'])
    counts = {k: sum(e['kind'] == k for e in entries) for k in ('instruction', 'history', 'dependency', 'source', 'test', 'other')}
    return {'schema': 'perennial.bootstrap.v1', 'archive_sha256': digest, 'archive_digest_matched': expected_sha256 is not None, 'archive_bytes': len(raw), 'inventory': entries, 'counts': counts, 'preserved_text': notes, 'gaps': gaps,
            'handoff': {'next_steps': ['Review preserved instructions and reconcile conflicts with the owner.', 'Verify dependencies and environment independently.', 'Review source and test evidence before proposing changes.', 'Retain the original archive alongside this report.'], 'missing_categories': [k for k in ('instruction', 'dependency', 'source', 'test') if counts[k] == 0], 'execution_authorized': False, 'semantic_comprehension_verified': False, 'test_execution_verified': False, 'note': 'Inventory and UTF-8 text extraction only; no instruction has been executed.'}}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    parser.add_argument('--expected-sha256')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    report = inspect_archive(args.archive, args.expected_sha256)
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=True, indent=2)
        f.write('\n')
    print(json.dumps({'counts': report['counts'], 'gaps': len(report['gaps']), 'output': str(args.output)}))

if __name__ == '__main__':
    main()
