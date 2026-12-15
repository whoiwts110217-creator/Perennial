"""Read-only local ecosystem health report and explicitly exported Spider adapter.
No Spider process is invoked. Shared-key envelopes provide authenticity only.
"""
import hashlib
import hmac
import time
import secrets
from perennial import encode
from dependencies import stored_report


def report(p, token):
    r=stored_report(p,token); values=list(r['components'].values())
    return {'schema':'perennial-health-v1','graph_revision':r['graph_revision'],
            'total':len(values),'healthy':sum(c['healthy'] for c in values),
            'available':sum(c['available'] for c in values),
            'blocked':sum(bool(c['blocked_by']) for c in values),
            'stopped':sum(c['mode']=='stopped' for c in values),
            'dormant':sum(c['mode']=='dormant' for c in values),
            'automatic_repair':False}


def _key(key):
    if type(key) is not bytes or len(key)!=32: raise ValueError('32-byte dedicated adapter key required')
    return key


def export_health(p, token, key, *, confirm=False, clock=time.time):
    if confirm is not True: raise PermissionError('owner must authorize sharing')
    body={'sender':'Perennial','recipient':'Spider','purpose':'read-only-health',
          'issued':int(clock()),'nonce':secrets.token_hex(16),'report':report(p,token)}
    return {'body':body,'mac':hmac.new(_key(key),encode(body),hashlib.sha256).hexdigest()}


def receive_health(envelope,key,seen,*,clock=time.time):
    if type(envelope) is not dict or set(envelope)!={'body','mac'}: raise ValueError('invalid envelope')
    body=envelope['body']; mac=envelope['mac']
    if type(mac) is not str or not hmac.compare_digest(mac,hmac.new(_key(key),encode(body),hashlib.sha256).hexdigest()):
        raise PermissionError('invalid authentication')
    if type(body) is not dict or set(body)!={'sender','recipient','purpose','issued','nonce','report'} or (body['sender'],body['recipient'],body['purpose'])!=('Perennial','Spider','read-only-health'):
        raise ValueError('unexpected routing')
    now=int(clock()); issued=body['issued']; nonce=body['nonce']
    if type(issued) is not int or not now-60<=issued<=now or type(nonce) is not str or len(nonce)!=32 or any(c not in '0123456789abcdef' for c in nonce): raise PermissionError('invalid or expired message')
    r=body['report']; counts={'total','healthy','available','blocked','stopped','dormant'}
    if type(r) is not dict or set(r)!=counts|{'schema','graph_revision','automatic_repair'} or r['schema']!='perennial-health-v1' or r['automatic_repair'] is not False or type(r['graph_revision']) is not int or r['graph_revision']<1:
        raise ValueError('invalid report')
    if any(type(r[k]) is not int or not 0<=r[k]<=100 for k in counts) or not 1<=r['total']<=100 or any(r[k]>r['total'] for k in counts) or r['available']>r['healthy'] or r['stopped']+r['dormant']+r['available']>r['total']:
        raise ValueError('invalid counts')
    # Caller supplies a trusted local replay cache. No replay guarantee across restart.
    for n,t in list(seen.items()):
        if t<now-60: del seen[n]
    if nonce in seen: raise PermissionError('duplicate message')
    if len(seen)>=4096: raise RuntimeError('replay cache full')
    seen[nonce]=issued
    return dict(r)
