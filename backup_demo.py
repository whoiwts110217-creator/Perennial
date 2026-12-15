"""Reproducible disaster recovery drill; touches temporary simulated state only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import secrets
from perennial import Perennial
from backup import create_backup, inspect_backup, recover_backup

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/'primary').mkdir(); (root/'backup').mkdir(); (root/'recovered').mkdir()
    primary = root/'primary'/'state.db'
    backup = root/'backup'/'state.pbackup'
    destination = root/'recovered'/'state.db'
    token, key = secrets.token_urlsafe(32), secrets.token_bytes(32)
    p = Perennial(primary, token)
    p.register(token, 'simulated_editor', {'draft':'Good draft', 'revision': 7})
    p.checkpoint(token,'simulated_editor')
    create_backup(p, token, key, backup)
    p.close()
    primary.unlink()
    print('Primary database exists:', primary.exists())
    manifest = inspect_backup(backup, key)
    print('Backup authentication: verified')
    recover_backup(backup, destination, token, key, expected_package_sha256=manifest['package_sha256'], acknowledge_historical_state=True)
    recovered = Perennial(destination, token)
    print('Recovered state:', recovered.read(token,'simulated_editor'))
    print('Recovered mode:', recovered.status(token,'simulated_editor')['mode'])
    recovered.set_mode(token,'simulated_editor','active')
    print('Mode after explicit owner resume:', recovered.status(token,'simulated_editor')['mode'])
    recovered.close()
