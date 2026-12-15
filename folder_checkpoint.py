"""Capture a trusted, quiescent project folder into the existing bootstrap format.
No execution, exclusion rules, network access, or source modifications.
Not a filesystem snapshot or a defense against concurrent hostile writers.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from bootstrap import (BootstrapError, canonical, inspect_archive, MAX_ARCHIVE,
                       MAX_ENTRIES, MAX_FILE, MAX_TOTAL)


def safe_path(path):
    canonical(path)
    for part in path.split('/'):
        stem = part.split('.')[0].rstrip(' ')
        if (any(c in part for c in '<>"|?*') or
            re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]', stem, re.I)):
            raise BootstrapError('nonportable Windows path: ' + path)
        if len(part.encode('utf-16-le')) // 2 > 255:
            raise BootstrapError('path component too long')
    return unicodedata.normalize('NFC', path).casefold()


def checked_stat(path):
    s = path.lstat()
    if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
        raise BootstrapError('link or reparse point: ' + str(path))
    return s


def chain(path):
    for p in reversed((path, *path.parents)):
        if not stat.S_ISDIR(checked_stat(p).st_mode):
            raise BootstrapError('non-directory ancestor: ' + str(p))


def fingerprint(s):
    return (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def scan(root):
    chain(root)
    result, aliases, total = {}, set(), 0
    def visit(folder):
        nonlocal total
        before = checked_stat(folder)
        if not stat.S_ISDIR(before.st_mode):
            raise BootstrapError('directory changed during scan')
        with os.scandir(folder) as entries:
            for entry in entries:
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                key = safe_path(rel)
                if key in aliases or len(aliases) >= MAX_ENTRIES:
                    raise BootstrapError('path collision or entry limit')
                aliases.add(key)
                s = checked_stat(path)
                if s.st_dev != before.st_dev:
                    raise BootstrapError('cross-device entry')
                if stat.S_ISDIR(s.st_mode):
                    result[rel] = ('directory', fingerprint(s))
                    visit(path)
                elif stat.S_ISREG(s.st_mode):
                    if s.st_nlink != 1:
                        raise BootstrapError('hard-linked file unsupported')
                    total += s.st_size
                    if s.st_size > MAX_FILE or total > MAX_TOTAL:
                        raise BootstrapError('source size limit exceeded')
                    result[rel] = ('file', fingerprint(s))
                else:
                    raise BootstrapError('special file unsupported')
        if fingerprint(before) != fingerprint(checked_stat(folder)):
            raise BootstrapError('directory changed during scan')
    visit(root)
    return result


def read_entry(root, rel, expected):
    path = root.joinpath(*rel.split('/'))
    chain(path.parent)
    if fingerprint(checked_stat(path)) != expected:
        raise BootstrapError('source changed before read')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as f:
        if fingerprint(os.fstat(f.fileno())) != expected:
            raise BootstrapError('source changed at open')
        data = f.read(MAX_FILE + 1)
        if len(data) != expected[3] or fingerprint(os.fstat(f.fileno())) != expected:
            raise BootstrapError('source changed during read')
    if fingerprint(checked_stat(path)) != expected:
        raise BootstrapError('source changed after read')
    return data


def capture(source, output):
    # abspath does not follow links; reject link ancestors explicitly.
    root = Path(os.path.abspath(source)); output = Path(os.path.abspath(output))
    chain(root); chain(output.parent)
    if output.is_relative_to(root) or output.parent.resolve().is_relative_to(root.resolve()):
        raise BootstrapError('output must be outside source')
    if os.path.lexists(output):
        raise BootstrapError('output already exists')
    first = scan(root)
    hashes = {}
    # Private temporary archive. Existing bootstrap engine independently validates it.
    with tempfile.TemporaryDirectory(prefix='perennial-capture-', dir=output.parent) as tmp:
        candidate = Path(tmp) / 'snapshot.zip'
        with zipfile.ZipFile(candidate, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for rel, (kind, fp) in sorted(first.items()):
                if kind == 'directory':
                    z.writestr(rel + '/', b'')
                else:
                    data = read_entry(root, rel, fp)
                    hashes[rel] = hashlib.sha256(data).hexdigest()
                    z.writestr(rel, data)
                if candidate.stat().st_size > MAX_ARCHIVE:
                    raise BootstrapError('archive size limit exceeded')
        if scan(root) != first:
            raise BootstrapError('source inventory changed')
        for rel, digest in hashes.items():
            if hashlib.sha256(read_entry(root, rel, first[rel][1])).hexdigest() != digest:
                raise BootstrapError('source bytes changed during capture')
        if scan(root) != first:
            raise BootstrapError('source inventory changed during verification')
        report = inspect_archive(candidate)
        if {e['path']:e['sha256'] for e in report['inventory']} != hashes:
            raise BootstrapError('archive verification mismatch')
        # Exclusive output creation; remove only our incomplete output on normal failure.
        created = False
        try:
            with os.fdopen(os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as f:
                created = True
                with candidate.open('rb') as src:
                    while chunk := src.read(1024*1024): f.write(chunk)
                f.flush(); os.fsync(f.fileno())
            inspect_archive(output, report['archive_sha256'])
        except BaseException:
            if created: output.unlink(missing_ok=True)
            raise
    return {'schema':'perennial.folder_capture.v1','archive_sha256':report['archive_sha256'],
            'archive_bytes':report['archive_bytes'],'files':len(hashes),
            'directories':sorted(p for p,(k,_) in first.items() if k=='directory'),
            'consistency':'two-pass bytes and metadata; not atomic',
            'limitations':['Trusted quiescent source and output parent required',
                           'Archive stores file bytes and directory names, not ACLs, alternate streams, permissions or timestamps',
                           'Existing recovery stage restores file bytes, not empty directories',
                           'Plaintext archive; protect separately; no execution or secret filtering'],
            'execution_authorized':False,'bootstrap':report}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source'); p.add_argument('output'); p.add_argument('--confirm-quiescent-private-source',action='store_true',required=True)
    a=p.parse_args(); result=capture(a.source,a.output)
    # Avoid printing project text or filenames to the console by default.
    print(json.dumps({k:result[k] for k in ('schema','archive_sha256','archive_bytes','files','consistency','limitations','execution_authorized')},indent=2))

if __name__=='__main__': main()
