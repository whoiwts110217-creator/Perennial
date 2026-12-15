"""Explicitly provisioned local health inbox. Accepts authenticated aggregates only.
Replay safety assumes the receiver DB, clock and key remain under trusted control.
"""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from ecosystem import _key, receive_health
from perennial import encode

MAX_ENVELOPE = 8192

class Receiver:
    def __init__(self, path, key, *, create=False, clock=time.time):
        self.key = _key(key)
        self.clock = clock
        path = Path(path).absolute()
        self.binding = hmac.new(key, b'perennial-spider-inbox-v1', hashlib.sha256).hexdigest()
        if create:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        self.db = sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, isolation_level=None, timeout=5)
        try:
            self.db.execute('PRAGMA synchronous=FULL')
            if create:
                self.db.executescript('''BEGIN IMMEDIATE;
                CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), binding TEXT NOT NULL,
                    highwater INTEGER NOT NULL, accepted INTEGER NOT NULL, latest TEXT);
                CREATE TABLE nonces (nonce TEXT PRIMARY KEY, issued INTEGER NOT NULL);
                ''')
                self.db.execute('INSERT INTO state VALUES(1,?,-1,0,NULL)', (self.binding,))
                self.db.execute('COMMIT')
            self._state()
            self.db.execute('SELECT nonce, issued FROM nonces LIMIT 0')
            # Upgrade only after authenticating the existing inbox.
            self.db.execute('CREATE TABLE IF NOT EXISTS health_history (sequence INTEGER PRIMARY KEY, record TEXT NOT NULL)')
        except BaseException:
            self.db.close()
            raise

    def _state(self):
        row = self.db.execute('SELECT binding,highwater,accepted,latest FROM state WHERE id=1').fetchone()
        if row is None or not hmac.compare_digest(row[0], self.binding):
            raise PermissionError('wrong receiver key or uninitialized inbox')
        return row

    def accept(self, envelope):
        if len(encode(envelope)) > MAX_ENVELOPE:
            raise ValueError('oversized health message')
        now = int(self.clock())
        # Validate authentication and schema before acquiring write lock.
        report = receive_health(envelope, self.key, {}, clock=lambda: now)
        nonce, issued = envelope['body']['nonce'], envelope['body']['issued']
        self.db.execute('BEGIN IMMEDIATE')
        try:
            _, highwater, count, latest = self._state()
            if now < highwater:
                raise PermissionError('receiver clock moved backwards')
            self.db.execute('DELETE FROM nonces WHERE issued < ?', (now-60,))
            if self.db.execute('SELECT 1 FROM nonces WHERE nonce=?',(nonce,)).fetchone():
                raise PermissionError('duplicate message')
            if self.db.execute('SELECT count(*) FROM nonces').fetchone()[0] >= 4096:
                raise RuntimeError('replay cache full')
            # Delayed reports may be authentic but should not replace a newer report.
            previous = json.loads(latest) if latest else None
            if previous is not None and issued < previous['issued']:
                raise PermissionError('out-of-order health report')
            self.db.execute('INSERT INTO nonces VALUES(?,?)',(nonce,issued))
            record = {'issued':issued,'received':now,'report':report}
            self.db.execute('INSERT INTO health_history VALUES(?,?)', (count+1,encode(record).decode()))
            self.db.execute('UPDATE state SET highwater=?,accepted=?,latest=? WHERE id=1',
                            (now,count+1,encode(record).decode()))
            self.db.execute('COMMIT')
            return record
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def status(self):
        _, highwater, count, latest = self._state()
        return {'accepted':count,'latest':json.loads(latest) if latest else None,
                'clock_highwater':highwater,'automatic_repair':False}

    def history(self, *, after=0, limit=100):
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('invalid history bounds')
        self.db.execute('BEGIN')
        try:
            _, _, count, _ = self._state()
            first = self.db.execute('SELECT min(sequence) FROM health_history').fetchone()[0]
            rows = self.db.execute('SELECT sequence,record FROM health_history WHERE sequence>? ORDER BY sequence LIMIT ?', (after,limit)).fetchall()
            result = {'accepted':count, 'first_recorded_sequence':first,
                      'unavailable_earlier_count':first-1 if first is not None else count,
                      'reports':[{'sequence':n, **json.loads(data)} for n,data in rows]}
            self.db.execute('COMMIT')
            return result
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init','receive','status','history'])
    parser.add_argument('--db',required=True)
    parser.add_argument('--after',type=int,default=0)
    parser.add_argument('--limit',type=int,default=100)
    args=parser.parse_args()
    try:
        key=bytes.fromhex(os.environ.get('PERENNIAL_HEALTH_KEY',''))
        receiver=Receiver(args.db,key,create=args.action=='init')
        try:
            if args.action=='receive':
                data=sys.stdin.buffer.read(MAX_ENVELOPE+1)
                if len(data)>MAX_ENVELOPE: raise ValueError('oversized input')
                result=receiver.accept(json.loads(data))
            elif args.action=='history': result=receiver.history(after=args.after,limit=args.limit)
            else: result=receiver.status()
            print(json.dumps(result,sort_keys=True))
        finally: receiver.close()
    except (ValueError,TypeError,KeyError,PermissionError,RuntimeError,OSError,sqlite3.Error) as exc:
        print('Inbox rejected request: '+str(exc),file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
