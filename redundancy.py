"""Replicate only an explicitly approved, authenticated encrypted package.
Paths must be privately controlled, regular files; no discovery or deletion.
"""
import hmac
import stat
from pathlib import Path
from backup import _read, _publish
from encrypted_backup import _decode_encrypted, MAX_ENCRYPTED, recover_encrypted_backup
from perennial import digest


def _verified(path, key, expected):
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('regular backup file required')
    data = _read(path, MAX_ENCRYPTED)
    if not isinstance(expected, str) or not hmac.compare_digest(digest(data), expected):
        raise PermissionError('package hash differs from approval')
    _decode_encrypted(data, key)
    return data


def replicate(perennial, owner_token, key, source, destination, expected_sha256, *, confirm=False):
    if confirm is not True:
        raise PermissionError('explicit replica confirmation required')
    with perennial.tx():
        perennial._auth(owner_token)
    destination = Path(destination)
    if destination.parent.is_symlink() or not destination.parent.is_dir():
        raise ValueError('trusted destination directory required')
    data = _verified(source, key, expected_sha256)
    _publish(destination, data)
    _verified(destination, key, expected_sha256)
    with perennial.tx():
        perennial._event('', 'backup_replicated', expected_sha256)
    return {'package_sha256': expected_sha256, 'destination': str(destination), 'bytes': len(data)}


def recover_from_replicas(paths, destination, owner_token, key, *, expected_sha256, acknowledge_historical_state=False):
    if acknowledge_historical_state is not True:
        raise PermissionError('explicit historical-state acknowledgment required')
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= 20:
        raise ValueError('explicit list of 1–20 replica paths required')
    rejected = []
    for path in paths:
        try:
            _verified(path, key, expected_sha256)
        except (OSError, ValueError, PermissionError):
            rejected.append(str(path))
            continue
        # Re-authenticates exact bytes, validates owner, and refuses existing destination.
        result = recover_encrypted_backup(path, destination, owner_token, key,
                  expected_package_sha256=expected_sha256, acknowledge_historical_state=True)
        return {**result, 'source': str(path), 'rejected': rejected}
    raise ValueError('no authenticated copy of the explicitly approved package')
