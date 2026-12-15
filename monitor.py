"""Foreground, read-only health monitoring of an explicitly selected sandbox DB."""
import argparse
import json
import os
import signal
import threading
from pathlib import Path
from dependencies import stored_report
from perennial import Perennial


def monitor(perennial, owner_token, stop, emit, *, interval=1.0, max_samples=60):
    if type(max_samples) is not int or not 1 <= max_samples <= 10000:
        raise ValueError('sample limit must be 1–10000')
    if type(interval) not in (float, int) or not .05 <= interval <= 3600:
        raise ValueError('interval must be 0.05–3600 seconds')
    count, previous = 0, None
    while count < max_samples and not stop.is_set():
        report = stored_report(perennial, owner_token)
        if stop.is_set():
            break
        count += 1
        if report != previous:
            emit({'sample': count, 'report': report})
            previous = report
        if count < max_samples and stop.wait(interval):
            break
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True)
    parser.add_argument('--interval', type=float, default=1)
    parser.add_argument('--samples', type=int, default=60)
    args = parser.parse_args()
    if not Path(args.db).is_file():
        parser.error('existing sandbox database required')
    token = os.environ.get('PERENNIAL_OWNER_TOKEN')
    if not token:
        parser.error('PERENNIAL_OWNER_TOKEN required')
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    p = Perennial(args.db, token)
    try:
        count = monitor(p, token, stop, lambda event: print(json.dumps(event), flush=True), interval=args.interval, max_samples=args.samples)
        print(json.dumps({'samples': count, 'stopped': stop.is_set()}), flush=True)
    finally:
        p.close()

if __name__ == '__main__':
    main()
