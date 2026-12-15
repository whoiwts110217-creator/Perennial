"""Portable, authenticated backups for owner-selected local sandbox paths.
No automatic recovery, overwriting, deletion, or network access.
"""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from perennial import Perennial, digest

FORMAT = 'perennial-backup/1'
MAX_DB = 32 * 1024 * 1024
MAX_PACKAGE = 46 * 1024 * 1024


def _key(key):
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError('a separate random 32-byte recovery key is required')
    return key


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _sign(body, key):
    return hmac.new(_key(key), _canonical(body), hashlib.sha256).hexdigest()


def _publish(path, data):
    """Atomically publish a complete file without replacing an existing path."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.perennial-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)  # fails closed if path exists or FS lacks hard links
    finally:
        os.unlink(tmp)


def _read(path, limit):
    with open(path, 'rb') as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError('backup size limit exceeded')
    return data


def _validate_db(db, token):
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise ValueError('SQLite integrity check failed')
    if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
        raise ValueError('foreign key check failed')
    row = db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
    if row is None:
        raise ValueError('missing owner verifier')
    salt, expected = row[0].split(':')
    if not isinstance(token, str) or not hmac.compare_digest(Perennial._derive(token, salt), expected):
        raise PermissionError('owner authorization required')
    for mode, state, checksum in db.execute('SELECT mode,state,hash FROM apps'):
        if mode == 'deleted':
            if state is not None or checksum is not None:
                raise ValueError('invalid tombstone')
        elif mode not in ('active', 'dormant', 'stopped') or state is None or digest(state) != checksum:
            raise ValueError('invalid or corrupt application state')
        else:
            json.loads(state)
    for state, checksum in db.execute('SELECT state,hash FROM snapshots'):
        if digest(state) != checksum:
            raise ValueError('corrupt checkpoint')
        json.loads(state)
    if db.execute("SELECT 1 FROM snapshots JOIN apps ON snapshots.app=apps.id WHERE apps.mode='deleted'").fetchone():
        raise ValueError('deleted app has checkpoints')


def _build_package(perennial, owner_token, recovery_key):
    """Take a consistent SQLite snapshot, excluding all outstanding approvals."""
    _key(recovery_key)
    with perennial.tx():
        perennial._auth(owner_token)
    with tempfile.TemporaryDirectory() as tmp:
        copy_path = Path(tmp) / 'copy.db'
        db = sqlite3.connect(copy_path, isolation_level=None)
        try:
            perennial.db.backup(db)
            db.execute('PRAGMA journal_mode=DELETE')
            _validate_db(db, owner_token)
            db.execute('DELETE FROM plans')
            # Compact the copy, excluding deleted/free-page content where possible.
            db.execute('VACUUM')
            body = {'format': FORMAT, 'schema': 1,
                    'database_sha256': '', 'database': ''}
        finally:
            db.close()
        data = _read(copy_path, MAX_DB)
    body['database_sha256'] = digest(data)
    body['database'] = base64.b64encode(data).decode('ascii')
    package = _canonical({'manifest': body, 'hmac_sha256': _sign(body, recovery_key)})
    return package, data


def create_backup(perennial, owner_token, recovery_key, destination):
    package, data = _build_package(perennial, owner_token, recovery_key)
    _publish(destination, package)
    return {'format': FORMAT, 'package_sha256': digest(package), 'database_sha256': digest(data)}


def _decode(path, key):
    _key(key)
    return _decode_package(_read(path, MAX_PACKAGE), key)


def _decode_package(package, key):
    _key(key)
    if len(package) > MAX_PACKAGE:
        raise ValueError('backup size limit exceeded')
    envelope = json.loads(package)
    if not isinstance(envelope, dict) or set(envelope) != {'manifest', 'hmac_sha256'}:
        raise ValueError('invalid backup envelope')
    body = envelope['manifest']
    signature = envelope['hmac_sha256']
    if not isinstance(signature, str) or not hmac.compare_digest(_sign(body, key), signature):
        raise PermissionError('backup authentication failed')
    if (not isinstance(body, dict) or set(body) != {'format','schema','database_sha256','database'}
            or body['format'] != FORMAT or type(body['schema']) is not int or body['schema'] != 1):
        raise ValueError('unsupported backup format or schema')
    data = base64.b64decode(body['database'], validate=True)
    if len(data) > MAX_DB or digest(data) != body['database_sha256']:
        raise ValueError('backup database checksum or size invalid')
    return package, data, body


def inspect_backup(path, recovery_key):
    package, data, body = _decode(path, recovery_key)
    return {'format': FORMAT, 'schema': 1, 'package_sha256': digest(package),
            'database_sha256': body['database_sha256'], 'database_bytes': len(data)}


def recover_backup(path, destination, owner_token, recovery_key, *, expected_package_sha256,
                   acknowledge_historical_state=False):
    """Recover only to a new file; explicitly accept point-in-time state.

    Never restores outstanding approvals or starts any application. A historical
    backup cannot know about later stops, purges, or owner decisions.
    """
    if acknowledge_historical_state is not True:
        raise PermissionError('explicit historical-state acknowledgment required')
    package, data, _ = _decode(path, recovery_key)
    if not isinstance(expected_package_sha256, str) or not hmac.compare_digest(digest(package), expected_package_sha256):
        raise PermissionError('backup differs from approved package')
    return _recover_data(data, destination, owner_token, digest(package))


def _recover_data(data, destination, owner_token, package_hash):
    destination = Path(destination)
    for suffix in ('', '-wal', '-shm', '-journal'):
        if os.path.lexists(str(destination) + suffix):
            raise FileExistsError('recovery destination or SQLite sidecar already exists')
    with tempfile.TemporaryDirectory() as tmp:
        copy_path = Path(tmp) / 'recovery.db'
        copy_path.write_bytes(data)
        db = sqlite3.connect(copy_path, isolation_level=None)
        try:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA journal_mode=DELETE')
            _validate_db(db, owner_token)
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DELETE FROM plans')
                # Fail closed: historical active apps must be explicitly resumed.
                db.execute("UPDATE apps SET mode='stopped',rev=rev+1 WHERE mode='active'")
                db.execute("INSERT INTO events(at,app,action,detail) VALUES(strftime('%s','now'),'','backup_recovered',?)", (package_hash,))
                db.execute('COMMIT')
            except BaseException:
                db.execute('ROLLBACK')
                raise
            _validate_db(db, owner_token)
            db.execute('VACUUM')
        finally:
            db.close()
        _publish(destination, _read(copy_path, MAX_DB))
    return {'package_sha256': package_hash, 'destination': str(destination), 'started_apps': 0}
