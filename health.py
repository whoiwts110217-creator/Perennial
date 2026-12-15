"""Read-only diagnosis for explicitly registered simulated application components."""
import json
from perennial import digest


def _valid(data, checksum):
    try:
        if digest(data) != checksum:
            return False
        json.loads(data)
        return True
    except (TypeError, ValueError, UnicodeError):
        return False


def health_report(perennial, owner_token, app):
    with perennial.tx():
        perennial._auth(owner_token)
        row = perennial._app(app)
        healthy = _valid(row['state'], row['hash'])
        snapshots = list(perennial.db.execute('SELECT id,state,hash FROM snapshots WHERE app=? ORDER BY id DESC', (app,)))
        valid = [s['id'] for s in snapshots if _valid(s['state'], s['hash'])]
        damaged = [s['id'] for s in snapshots if s['id'] not in valid]
        candidate = valid[0] if not healthy and valid and row['mode'] != 'stopped' else None
        return {'app': app, 'mode': row['mode'], 'revision': row['rev'], 'healthy': healthy,
                'valid_checkpoints': valid, 'damaged_checkpoints': damaged,
                'suggested_restore': candidate, 'automatic_repair': False}


def propose_repair(perennial, owner_token, app, ttl=60):
    report = health_report(perennial, owner_token, app)
    if report['suggested_restore'] is None:
        raise PermissionError('no eligible repair; stopped or healthy or no verified checkpoint')
    plan = perennial.plan_restore(owner_token, app, report['suggested_restore'], ttl)
    # The diagnosis and proposal are separate transactions: never keep stale approval.
    if plan['revision'] != report['revision'] or plan['current_integrity_ok']:
        perennial.cancel_restore(owner_token, plan['approval'])
        raise PermissionError('state changed; request a fresh diagnosis')
    return plan
