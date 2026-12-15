"""Owner-only inventory and one-file retention actions in a dedicated trusted directory.
No background deletion. Never deletes the last authenticated package for this key.
Assumes a private directory and no concurrent filesystem changes by other programs.
"""
import os
import stat
from pathlib import Path
from encrypted_backup import inspect_encrypted_backup


def inventory(perennial, owner_token, recovery_key, directory):
    with perennial.tx():
        perennial._auth(owner_token)
    directory = Path(directory)
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError('use a dedicated non-symlink backup directory')
    result = []
    for path in sorted(directory.glob('*.penc')):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            result.append({'name': path.name, 'status': 'skipped'})
            continue
        try:
            data = inspect_encrypted_backup(path, recovery_key)
        except (ValueError, PermissionError, OSError):
            result.append({'name': path.name, 'status': 'unverified'})
            continue
        result.append({'name': path.name, 'status': 'authenticated', 'sha256': data['package_sha256'],
                       'mtime_ns': info.st_mtime_ns, 'bytes': info.st_size})
    return result


def retention_candidates(perennial, owner_token, recovery_key, directory, keep=3):
    if type(keep) is not int or keep < 1:
        raise ValueError('keep must be a positive integer')
    valid = [x for x in inventory(perennial, owner_token, recovery_key, directory) if x['status'] == 'authenticated']
    valid.sort(key=lambda x: (x['mtime_ns'], x['name']), reverse=True)
    return valid[keep:]


def delete_candidate(perennial, owner_token, recovery_key, directory, name, expected_sha256, *, keep=3, confirm=False):
    if confirm is not True:
        raise PermissionError('explicit retention deletion confirmation required')
    if not isinstance(name, str) or Path(name).name != name or not name.endswith('.penc'):
        raise ValueError('expected a backup basename')
    candidates = retention_candidates(perennial, owner_token, recovery_key, directory, keep)
    if not any(x['name'] == name and x['sha256'] == expected_sha256 for x in candidates):
        raise PermissionError('not an eligible, hash-matched retention candidate')
    path = Path(directory) / name
    # Recheck the exact object before unlinking. Not a defense against a hostile directory writer.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or inspect_encrypted_backup(path, recovery_key)['package_sha256'] != expected_sha256:
        raise PermissionError('backup changed')
    with perennial.tx():
        perennial._auth(owner_token)
        perennial._event('', 'retention_delete_requested', name + ':' + expected_sha256)
    os.unlink(path)
    with perennial.tx():
        perennial._event('', 'retention_deleted', name + ':' + expected_sha256)
