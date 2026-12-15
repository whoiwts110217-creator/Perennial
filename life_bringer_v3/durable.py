"""Durable simulated adapter. SQLite transaction owns both queue and job state."""
import sqlite3, secrets, hashlib, json, hmac
from contextlib import contextmanager

class DurableBringer:
    def __init__(self, path, capacity=1):
        if type(capacity) is not int or capacity < 1: raise ValueError('capacity')
        self.db=sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS peers(name TEXT PRIMARY KEY, digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS work(id INTEGER PRIMARY KEY, owner TEXT REFERENCES peers(name), payload TEXT NOT NULL, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, work INTEGER REFERENCES work(id), state TEXT NOT NULL, result INTEGER);
        CREATE UNIQUE INDEX IF NOT EXISTS active_work ON jobs(work) WHERE state IN ('offered','approved','done');
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, job TEXT, event TEXT);
        CREATE TRIGGER IF NOT EXISTS no_event_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TABLE IF NOT EXISTS config(capacity INTEGER NOT NULL);''')
        with self.tx():
            row=self.db.execute('SELECT capacity FROM config').fetchone()
            if row is None: self.db.execute('INSERT INTO config VALUES (?)',(capacity,))
            elif row[0]!=capacity: raise ValueError('capacity mismatch')
        self.capacity=capacity
    @contextmanager
    def tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try: yield; self.db.commit()
        except BaseException: self.db.rollback(); raise
    def close(self): self.db.close()
    def register(self,name):
        token=secrets.token_hex(32)
        with self.tx(): self.db.execute('INSERT INTO peers VALUES (?,?)',(name,self.digest(token)))
        return token
    @staticmethod
    def digest(token): return hashlib.sha256(token.encode()).hexdigest()
    def auth(self,name,token):
        row=self.db.execute('SELECT digest FROM peers WHERE name=?',(name,)).fetchone()
        if not row or not hmac.compare_digest(row[0],self.digest(token)): raise PermissionError('invalid credential')
    def enqueue(self,name,token,payload):
        if not isinstance(payload,(list,tuple)) or len(payload)>1000 or any(type(x) is not int or abs(x)>10**9 for x in payload): raise ValueError('unsupported payload')
        with self.tx():
            self.auth(name,token); self.db.execute('INSERT INTO work(owner,payload) VALUES (?,?)',(name,json.dumps(payload)))
    def log(self,key,event): self.db.execute('INSERT INTO events(job,event) VALUES (?,?)',(key,event))
    def ask(self,name):
        with self.tx():
            row=self.db.execute("SELECT id FROM work WHERE owner=? AND done=0 AND NOT EXISTS (SELECT 1 FROM jobs WHERE work=work.id AND state IN ('offered','approved','done')) ORDER BY id LIMIT 1",(name,)).fetchone()
            if not row: return None
            key=secrets.token_hex(16); self.db.execute("INSERT INTO jobs VALUES (?,?,'offered',NULL)",(key,row[0])); self.log(key,'offered'); return {'version':1,'job':key,'message':'May I help with this sum?'}
    def transition(self,key,name,token,action):
        with self.tx():
            self.auth(name,token)
            row=self.db.execute('SELECT j.state,w.owner,w.id FROM jobs j JOIN work w ON j.work=w.id WHERE j.id=?',(key,)).fetchone()
            if not row or row[1]!=name: raise PermissionError('not owner')
            state,_,wid=row
            if action=='approve' and state=='offered':
                if self.db.execute("SELECT count(*) FROM jobs WHERE state='approved'").fetchone()[0]>=self.capacity: raise RuntimeError('capacity exhausted')
                target='approved'
            elif action=='revoke' and state in ('offered','approved'): target='revoked'
            elif action=='rollback' and state=='done':
                target='rolled_back'; self.db.execute('UPDATE work SET done=0 WHERE id=?',(wid,))
            else: raise ValueError('invalid transition')
            self.db.execute('UPDATE jobs SET state=?,result=NULL WHERE id=?',(target,key)); self.log(key,target)
    def execute(self,key):
        with self.tx():
            row=self.db.execute('SELECT j.state,w.id,w.payload,w.done FROM jobs j JOIN work w ON j.work=w.id WHERE j.id=?',(key,)).fetchone()
            if not row or row[0]!='approved' or row[3]: raise PermissionError('approval required')
            result=sum(json.loads(row[2])); self.db.execute('UPDATE work SET done=1 WHERE id=?',(row[1],)); self.db.execute("UPDATE jobs SET state='done',result=? WHERE id=?",(result,key)); self.log(key,'done'); return result
