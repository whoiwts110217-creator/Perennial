"""Opt-in AES-256-GCM backup packages. Owner and recovery key still required."""
import hashlib
import hmac
import secrets
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from backup import (_key, _build_package, _decode_package, _read, _publish,
                    _recover_data, MAX_PACKAGE)
from perennial import digest

HEADER = b'PERENNIAL-AEAD-1\x00'
MAX_ENCRYPTED = MAX_PACKAGE + len(HEADER) + 12 + 16


def _subkey(key, purpose):
    return hmac.new(_key(key), b'perennial/v3/' + purpose, hashlib.sha256).digest()


def create_encrypted_backup(perennial, owner_token, recovery_key, destination):
    package, _ = _build_package(perennial, owner_token, _subkey(recovery_key, b'manifest'))
    if len(package) > MAX_PACKAGE:
        raise ValueError('backup size limit exceeded')
    nonce = secrets.token_bytes(12)
    data = HEADER + nonce + AESGCM(_subkey(recovery_key, b'encryption')).encrypt(nonce, package, HEADER)
    _publish(destination, data)
    return {'format': 'perennial-aead/1', 'package_sha256': digest(data), 'bytes': len(data)}


def _decode_encrypted(data, recovery_key):
    if not data.startswith(HEADER) or len(data) < len(HEADER) + 28 or len(data) > MAX_ENCRYPTED:
        raise ValueError('invalid encrypted package')
    n = len(HEADER)
    try:
        plaintext = AESGCM(_subkey(recovery_key, b'encryption')).decrypt(data[n:n+12], data[n+12:], HEADER)
    except InvalidTag as exc:
        raise PermissionError('encrypted backup authentication failed') from exc
    _, db, _ = _decode_package(plaintext, _subkey(recovery_key, b'manifest'))
    return db


def inspect_encrypted_backup(path, recovery_key):
    data = _read(path, MAX_ENCRYPTED)
    db = _decode_encrypted(data, recovery_key)
    return {'format': 'perennial-aead/1', 'package_sha256': digest(data), 'database_bytes': len(db)}


def recover_encrypted_backup(path, destination, owner_token, recovery_key, *, expected_package_sha256,
                             acknowledge_historical_state=False):
    if acknowledge_historical_state is not True:
        raise PermissionError('explicit historical-state acknowledgment required')
    data = _read(path, MAX_ENCRYPTED)
    actual = digest(data)
    if not isinstance(expected_package_sha256, str) or not hmac.compare_digest(expected_package_sha256, actual):
        raise PermissionError('backup differs from approved package')
    return _recover_data(_decode_encrypted(data, recovery_key), destination, owner_token, actual)
