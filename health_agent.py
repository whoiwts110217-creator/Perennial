"""Bounded opt-in health emitter: signed aggregates, no repairs or network scanning."""
import argparse
import json
import os
import signal
import threading
import time
from pathlib import Path
from ecosystem import export_health
from perennial import Perennial


def run_agent(p, token, key, stop, emit, *, confirm=False, interval=1,
              max_samples=60, heartbeat=30, clock=time.time, monotonic=time.monotonic):
    if confirm is not True: raise PermissionError('owner must authorize repeated sharing')
    if type(interval) not in (float,int) or not .05<=interval<=3600: raise ValueError('invalid interval')
    if type(max_samples) is not int or not 1<=max_samples<=10000: raise ValueError('invalid sample limit')
    if type(heartbeat) not in (float,int) or not .05<=heartbeat<=3600: raise ValueError('invalid heartbeat')
    samples=sent=0
    previous=last=None
    while samples<max_samples and not stop.is_set():
        message=export_health(p,token,key,confirm=True,clock=clock)
        if stop.is_set(): break
        samples+=1
        current=message['body']['report']; now=monotonic()
        if previous!=current or last is None or now-last>=heartbeat:
            emit(message)
            previous=current; last=now; sent+=1
        if samples<max_samples and stop.wait(interval): break
    return {'samples':samples,'sent':sent,'stopped':stop.is_set()}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True)
    parser.add_argument('--confirm-share',action='store_true')
    parser.add_argument('--interval',type=float,default=1)
    parser.add_argument('--samples',type=int,default=60)
    parser.add_argument('--heartbeat',type=float,default=30)
    args=parser.parse_args()
    if not args.confirm_share: parser.error('explicit sharing confirmation required')
    if not Path(args.db).is_file(): parser.error('existing sandbox database required')
    token=os.environ.get('PERENNIAL_OWNER_TOKEN')
    if not token: parser.error('owner token required')
    try: key=bytes.fromhex(os.environ.get('PERENNIAL_HEALTH_KEY',''))
    except ValueError: parser.error('invalid health key')
    if len(key)!=32: parser.error('32-byte health key required')
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM): signal.signal(sig,lambda *_:stop.set())
    p=Perennial(args.db,token)
    try:
        run_agent(p,token,key,stop,lambda e:print(json.dumps(e),flush=True),confirm=True,
                  interval=args.interval,max_samples=args.samples,heartbeat=args.heartbeat)
    finally: p.close()

if __name__=='__main__': main()
