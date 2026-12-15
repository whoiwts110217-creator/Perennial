"""Atomic, owner-reviewed repair of registered simulated source components.
No external files or processes are modified; all members remain dormant.
"""
import json
from dependencies import GRAPH_KEY, validate_graph
from perennial import encode, digest
from validated_repair import _review, _apply_review


def _prepare(p, requests):
    if type(requests) is not dict or not 2 <= len(requests) <= 16:
        raise ValueError('provide 2–16 distinct registered component requests')
    config = p.db.execute('SELECT value FROM meta WHERE key=?', (GRAPH_KEY,)).fetchone()
    if config is None:
        raise ValueError('saved dependency graph required')
    config = json.loads(config[0]); graph = config['graph']; order = validate_graph(graph)
    if config['sha256'] != digest(encode(graph)):
        raise ValueError('dependency graph integrity mismatch')
    if not set(requests) <= set(graph):
        raise ValueError('component absent from saved graph')
    affected = set(requests)
    for name in order:
        if affected.intersection(graph[name]): affected.add(name)
    state = {}
    for name in order:
        row = p._app(name)
        if name in affected and row['mode'] not in ('dormant','stopped'):
            raise PermissionError('affected components must be dormant or stopped')
        state[name] = {'revision': row['rev'], 'mode': row['mode'],
                       'recorded_sha256': row['hash'], 'actual_sha256': digest(row['state'])}
    prepared = []
    for name in order:
        if name not in requests: continue
        req = requests[name]
        if type(req) is not dict or set(req) != {'checkpoint','vectors','validator'} or type(req['checkpoint']) is not int:
            raise ValueError('invalid component request')
        review, target, row = _review(p, name, req['checkpoint'], req['vectors'], req['validator'])
        if target['hash'] == digest(row['state']) == row['hash']:
            raise ValueError('component already matches checkpoint')
        prepared.append((name, req['checkpoint'], review, target, row))
    plan = {'graph_revision':config['revision'], 'graph_sha256':config['sha256'],
            'affected':[n for n in order if n in affected], 'state':state,
            'repairs':[r[2] for r in prepared], 'automatic_resume':False}
    return plan, prepared


def review_group(p, token, requests):
    with p.tx():
        p._auth(token)
        return _prepare(p, requests)[0]


def apply_group(p, token, requests, *, approved_review, confirm=False):
    if confirm is not True:
        raise PermissionError('explicit group repair confirmation required')
    with p.tx():
        p._auth(token)
        plan, prepared = _prepare(p, requests)
        if encode(plan) != encode(approved_review):
            raise PermissionError('group review changed; request fresh approval')
        results = [_apply_review(p, name, checkpoint, review, target, row)
                   for name, checkpoint, review, target, row in prepared]
        p._event('', 'group_repair', digest(encode(plan)))
        return {'repairs':results,'affected':plan['affected'],'resumed':False,
                'complete_rollback_available':all(r['rollback_checkpoint'] is not None for r in results)}
