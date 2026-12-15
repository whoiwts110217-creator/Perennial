"""Stage a versioned source-text component from a verified checkpoint.

Never runs, imports, installs, replaces or automatically restores source code.
Use only an owner-controlled, exclusive local sandbox destination directory.
"""
import json
from pathlib import Path
from backup import _publish
from perennial import digest


def _source(row):
    state = json.loads(row['state'])
    if not isinstance(state, dict) or set(state) != {'kind','source'} or state['kind'] != 'source-text' or not isinstance(state['source'], str):
        raise ValueError('checkpoint is not a source-text component')
    data = state['source'].encode('utf-8')
    if not data or len(data) > 256 * 1024 or b'\x00' in data:
        raise ValueError('invalid source-text payload')
    return data


def _review(perennial, app, checkpoint):
    row = perennial._app(app)
    if row['mode'] == 'stopped':
        raise PermissionError('stopped component cannot be regenerated')
    snapshot = perennial._snap(app, checkpoint)
    data = _source(snapshot)
    return {'component': app, 'checkpoint': checkpoint, 'revision': row['rev'], 'checkpoint_sha256': snapshot['hash'], 'source_sha256': digest(data), 'bytes': len(data)}, data


def review_source(perennial, owner_token, app, checkpoint):
    with perennial.tx():
        perennial._auth(owner_token)
        plan, _ = _review(perennial, app, checkpoint)
        return plan


def stage_source(perennial, owner_token, app, checkpoint, destination, *, approved_review, confirm=False):
    if confirm is not True:
        raise PermissionError('explicit staging approval required')
    path = Path(destination)
    if path.suffix != '.txt':
        raise ValueError('review-only .txt destination required')
    with perennial.tx():
        perennial._auth(owner_token)
        plan, data = _review(perennial, app, checkpoint)
        if plan != approved_review:
            raise PermissionError('component or checkpoint changed; review again')
        _publish(path, data)
    return {**plan, 'destination': str(path), 'executed': False, 'installed': False}
