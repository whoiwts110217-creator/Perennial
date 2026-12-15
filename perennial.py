"""Local continuity prototype for explicitly registered simulated applications."""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager

VERSION = '0.9.0'
MAX_BYTES = 1_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > MAX_BYTES:
        raise ValueError('state exceeds sandbox limit')
    return data


class Perennial:
    def __init__(self, path, owner_token, clock=time.time):
        if not isinstance(owner_token, str) or len(owner_token) < 16:
            raise ValueError('use an owner token of at least 16 characters')
        self.clock = clock
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS apps(id TEXT PRIMARY KEY, mode TEXT NOT NULL, rev INTEGER NOT NULL, state BLOB, hash TEXT);
        CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT, app TEXT NOT NULL REFERENCES apps(id), rev INTEGER NOT NULL, state BLOB NOT NULL, hash TEXT NOT NULL, label TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS plans(token TEXT PRIMARY KEY, app TEXT NOT NULL REFERENCES apps(id), snapshot INTEGER NOT NULL REFERENCES snapshots(id), rev INTEGER NOT NULL, expires REAL NOT NULL, target_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, app TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        ''')
        try:
            with self.tx():
                row = self.db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
                if row is None:
                    salt = secrets.token_hex(16)
                    self.db.execute("INSERT INTO meta VALUES ('owner',?)", (salt + ':' + self._derive(owner_token, salt),))
                else:
                    self._auth(owner_token)
        except BaseException:
            self.db.close()
            raise

    @staticmethod
    def _derive(token, salt):
        return hashlib.pbkdf2_hmac('sha256', token.encode(), bytes.fromhex(salt), 200_000).hex()

    def _auth(self, token):
        salt, expected = self.db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()[0].split(':')
        if not isinstance(token, str) or not hmac.compare_digest(self._derive(token, salt), expected):
            raise PermissionError('owner authorization required')

    @contextmanager
    def tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def _event(self, app, action, detail=''):
        self.db.execute('INSERT INTO events(at,app,action,detail) VALUES(?,?,?,?)', (self.clock(), app, action, detail))

    def _app(self, app):
        row = self.db.execute('SELECT * FROM apps WHERE id=?', (app,)).fetchone()
        if row is None or row['mode'] == 'deleted':
            raise KeyError('application not registered or deleted')
        return row

    @staticmethod
    def _verify(row):
        if digest(row['state']) != row['hash']:
            raise ValueError('integrity mismatch')

    def register(self, token, app, state):
        if not isinstance(app, str) or not app or len(app) > 100:
            raise ValueError('invalid application identifier')
        data = encode(state)
        with self.tx():
            self._auth(token)
            self.db.execute('INSERT INTO apps VALUES(?,?,?,?,?)', (app, 'active', 0, data, digest(data)))
            self._event(app, 'registered')

    def status(self, token, app):
        with self.tx():
            self._auth(token)
            row = self._app(app)
            return {'mode': row['mode'], 'revision': row['rev'], 'integrity_ok': digest(row['state']) == row['hash']}

    def read(self, token, app):
        with self.tx():
            self._auth(token)
            row = self._app(app)
            self._verify(row)
            return json.loads(row['state'])

    def write(self, token, app, state):
        data = encode(state)
        with self.tx():
            self._auth(token)
            row = self._app(app)
            if row['mode'] != 'active':
                raise PermissionError('application is not active')
            self._verify(row)
            self.db.execute('UPDATE apps SET rev=rev+1,state=?,hash=? WHERE id=?', (data, digest(data), app))
            self._event(app, 'state_written')

    def _snapshot(self, row, label):
        self._verify(row)
        cur = self.db.execute('INSERT INTO snapshots(app,rev,state,hash,label) VALUES(?,?,?,?,?)', (row['id'], row['rev'], row['state'], row['hash'], label))
        self._event(row['id'], 'checkpoint', str(cur.lastrowid))
        return cur.lastrowid

    def checkpoint(self, token, app, label='manual'):
        with self.tx():
            self._auth(token)
            return self._snapshot(self._app(app), label)

    def _snap(self, app, snapshot):
        row = self.db.execute('SELECT * FROM snapshots WHERE app=? AND id=?', (app, snapshot)).fetchone()
        if row is None:
            raise KeyError('checkpoint not found for application')
        self._verify(row)
        return row

    def plan_restore(self, token, app, snapshot, ttl=60):
        if not 0 < ttl <= 300:
            raise ValueError('restore permission must expire in 1–300 seconds')
        with self.tx():
            self._auth(token)
            row = self._app(app)
            if row['mode'] == 'stopped':
                raise PermissionError('stopped application cannot be restored')
            target = self._snap(app, snapshot)
            nonce = secrets.token_urlsafe(32)
            self.db.execute('INSERT INTO plans VALUES(?,?,?,?,?,?)', (digest(nonce.encode()), app, snapshot, row['rev'], self.clock()+ttl, target['hash']))
            self._event(app, 'restore_proposed', str(snapshot))
            return {'approval': nonce, 'target_hash': target['hash'], 'current_integrity_ok': digest(row['state']) == row['hash'], 'revision': row['rev']}

    def confirm_restore(self, token, approval):
        with self.tx():
            self._auth(token)
            key = digest(approval.encode())
            plan = self.db.execute('SELECT * FROM plans WHERE token=?', (key,)).fetchone()
            if plan is None or self.clock() >= plan['expires']:
                raise PermissionError('missing or expired restore approval')
            app = self._app(plan['app'])
            if app['rev'] != plan['rev'] or app['mode'] == 'stopped':
                raise PermissionError('application changed; request a fresh plan')
            target = self._snap(app['id'], plan['snapshot'])
            if target['hash'] != plan['target_hash']:
                raise PermissionError('checkpoint changed; request a fresh plan')
            if digest(app['state']) == app['hash']:
                self._snapshot(app, 'before_restore')
            else:
                self._event(app['id'], 'corrupt_state_not_checkpointed')
            self.db.execute('UPDATE apps SET state=?,hash=?,rev=rev+1 WHERE id=?', (target['state'], target['hash'], app['id']))
            self.db.execute('DELETE FROM plans WHERE app=?', (app['id'],))
            self._event(app['id'], 'restored', str(target['id']))

    def cancel_restore(self, token, approval):
        with self.tx():
            self._auth(token)
            key = digest(approval.encode())
            plan = self.db.execute('SELECT app FROM plans WHERE token=?', (key,)).fetchone()
            if plan is None:
                return False
            self.db.execute('DELETE FROM plans WHERE token=?', (key,))
            self._event(plan['app'], 'restore_cancelled')
            return True

    def checkpoints(self, token, app):
        with self.tx():
            self._auth(token)
            self._app(app)
            return [dict(r) for r in self.db.execute('SELECT id,rev,hash,label FROM snapshots WHERE app=? ORDER BY id', (app,))]

    def set_mode(self, token, app, mode):
        if mode not in ('active', 'dormant', 'stopped'):
            raise ValueError('invalid mode')
        with self.tx():
            self._auth(token)
            self._app(app)
            self.db.execute('UPDATE apps SET mode=?,rev=rev+1 WHERE id=?', (mode, app))
            self.db.execute('DELETE FROM plans WHERE app=?', (app,))
            self._event(app, 'mode_changed', mode)

    def purge(self, token, app, *, confirm=False):
        if confirm is not True:
            raise PermissionError('explicit deletion confirmation required')
        with self.tx():
            self._auth(token)
            self._app(app)
            self.db.execute('DELETE FROM plans WHERE app=?', (app,))
            self.db.execute('DELETE FROM snapshots WHERE app=?', (app,))
            self.db.execute("UPDATE apps SET mode='deleted',state=NULL,hash=NULL,rev=rev+1 WHERE id=?", (app,))
            self._event(app, 'purged')

    def journal(self, token):
        with self.tx():
            self._auth(token)
            return [dict(r) for r in self.db.execute('SELECT * FROM events ORDER BY id')]

    def close(self):
        self.db.close()
