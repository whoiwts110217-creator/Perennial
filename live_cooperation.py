"""Explicit, local-only diagnostic communication. No state, identifiers or keys sent
except a separately provisioned Life Bringer peer credential and boolean flags.
"""
import http.client
import json
from dependencies import dependency_report


def _call(port, endpoint, peer, credential, **fields):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('valid loopback port required')
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        body = json.dumps({'version': 2, 'peer': peer, **fields}, allow_nan=False)
        conn.request('POST', '/' + endpoint, body, {'Content-Type':'application/json', 'Authorization':'Bearer ' + credential})
        response = conn.getresponse()
        if response.status == 403:
            raise PermissionError('Life Bringer rejected credential')
        if response.status != 200:
            raise RuntimeError('Life Bringer did not accept request')
        raw = response.read(16385)
        if len(raw) > 16384:
            raise ValueError('response too large')
        return json.loads(raw)['result']
    finally:
        conn.close()


def request_review(perennial, owner_token, graph, *, port, peer, credential, confirm=False):
    if confirm is not True:
        raise PermissionError('explicit diagnostic sharing confirmation required')
    report = dependency_report(perennial, owner_token, graph)
    # Stopped applications are excluded from assistance; no background activity.
    flags = [not c['healthy'] for c in report['components'].values() if c['mode'] != 'stopped']
    if not any(flags):
        return None
    hello = _call(port, 'hello', peer, credential)
    review = _call(port, 'diagnostic-review', peer, credential, flags=flags, operation='diagnostic_review')
    if (not isinstance(review, dict) or review.get('repair_authorized') is not False
            or type(review.get('unhealthy')) is not int or review['unhealthy'] != sum(flags)
            or type(review.get('reviewed')) is not int or review['reviewed'] != len(flags)):
        raise ValueError('unexpected diagnostic reply')
    # Nothing in a response is executed; no restore permission is issued.
    return {'greeting': hello['message'], 'review': review, 'automatic_repair': False}
