"""V3 durable, scoped delegation. Only simulated integer sums are supported."""
import json, secrets, time, hmac
from durable import DurableBringer

class LeasedBringer(DurableBringer):
    def __init__(self,path,capacity=1,clock=time.time):
        super().__init__(path,capacity)
        self.clock=clock
        with self.tx():
            cols={r[1] for r in self.db.execute('PRAGMA table_info(jobs)')}
            for name,kind in [('approval_until','REAL'),('claim_until','REAL'),('claim_digest','TEXT')]:
                if name not in cols: self.db.execute(f'ALTER TABLE jobs ADD COLUMN {name} {kind}')
            # Legacy approvals were indefinite. Require renewed consent when upgrading.
            for (key,) in self.db.execute("SELECT id FROM jobs WHERE state='approved' AND approval_until IS NULL").fetchall():
                self.db.execute("UPDATE jobs SET state='expired' WHERE id=?",(key,)); self.log(key,'legacy approval expired on upgrade')
            self.db.execute('DROP INDEX IF EXISTS active_work')
            self.db.execute("CREATE UNIQUE INDEX active_work ON jobs(work) WHERE state IN ('offered','approved','running','done')")
    def _sweep(self,now):
        for key, in self.db.execute("SELECT id FROM jobs WHERE state IN ('approved','running') AND approval_until<=?",(now,)).fetchall():
            self.db.execute("UPDATE jobs SET state='expired',claim_until=NULL,claim_digest=NULL WHERE id=?",(key,)); self.log(key,'approval expired')
        for key, in self.db.execute("SELECT id FROM jobs WHERE state='running' AND claim_until<=?",(now,)).fetchall():
            self.db.execute("UPDATE jobs SET state='approved',claim_until=NULL,claim_digest=NULL WHERE id=?",(key,)); self.log(key,'worker lease expired; work returned')
    def sweep(self):
        with self.tx(): self._sweep(self.clock())
    def ask(self,name):
        # Override legacy selection to include leased work.
        with self.tx():
            self._sweep(self.clock())
            row=self.db.execute("SELECT id FROM work WHERE owner=? AND done=0 AND NOT EXISTS (SELECT 1 FROM jobs WHERE work=work.id AND state IN ('offered','approved','running','done')) ORDER BY id LIMIT 1",(name,)).fetchone()
            if not row: return None
            key=secrets.token_hex(16)
            self.db.execute("INSERT INTO jobs(id,work,state) VALUES (?,?,'offered')",(key,row[0])); self.log(key,'offered')
            return {'version':2,'job':key,'message':'May I help with this sum?'}
    def workload(self,name,token):
        with self.tx():
            self.auth(name,token); self._sweep(self.clock())
            pending=self.db.execute('SELECT count(*) FROM work WHERE owner=? AND done=0',(name,)).fetchone()[0]
            active=self.db.execute("SELECT count(*) FROM jobs WHERE state IN ('approved','running')").fetchone()[0]
            return {'pending':pending,'free_capacity':self.capacity-active,'capabilities':['sum']}
    def status(self,key,name,token):
        with self.tx():
            self.auth(name,token); self._sweep(self.clock())
            row=self.db.execute('SELECT j.state,j.result,j.approval_until FROM jobs j JOIN work w ON j.work=w.id WHERE j.id=? AND w.owner=?',(key,name)).fetchone()
            if not row: raise PermissionError('not owner')
            return dict(zip(('state','result','approval_until'),row))
    def transition(self,key,name,token,action,ttl=60):
        if action=='approve' and (type(ttl) is not int or not 1<=ttl<=3600): raise ValueError('approval TTL must be 1–3600 seconds')
        with self.tx():
            self.auth(name,token); now=self.clock(); self._sweep(now)
            row=self.db.execute('SELECT j.state,w.id FROM jobs j JOIN work w ON j.work=w.id WHERE j.id=? AND w.owner=?',(key,name)).fetchone()
            if not row: raise PermissionError('not owner')
            state,wid=row; expiry=None
            if action=='approve' and state=='offered':
                if self.db.execute("SELECT count(*) FROM jobs WHERE state IN ('approved','running')").fetchone()[0]>=self.capacity: raise RuntimeError('capacity exhausted')
                target='approved'; expiry=now+ttl
            elif action=='revoke' and state in ('offered','approved','running'): target='revoked'
            elif action=='rollback' and state=='done':
                target='rolled_back'; self.db.execute('UPDATE work SET done=0 WHERE id=?',(wid,))
            else: raise ValueError('invalid transition')
            self.db.execute('UPDATE jobs SET state=?,result=NULL,approval_until=?,claim_until=NULL,claim_digest=NULL WHERE id=?',(target,expiry,key)); self.log(key,target)
    def claim(self,ttl=10):
        if type(ttl) is not int or not 1<=ttl<=300: raise ValueError('worker TTL must be 1–300 seconds')
        with self.tx():
            now=self.clock(); self._sweep(now)
            row=self.db.execute("SELECT j.id,w.payload,j.approval_until FROM jobs j JOIN work w ON j.work=w.id WHERE j.state='approved' ORDER BY w.id LIMIT 1").fetchone()
            if not row: return None
            key,payload,expiry=row; token=secrets.token_hex(32); until=min(now+ttl,expiry)
            self.db.execute("UPDATE jobs SET state='running',claim_until=?,claim_digest=? WHERE id=?",(until,self.digest(token),key)); self.log(key,'worker claimed')
            return {'job':key,'claim':token,'payload':json.loads(payload),'lease_until':until}
    def finish(self,key,claim,result):
        if type(result) is not int: raise ValueError('integer result required')
        with self.tx():
            now=self.clock(); self._sweep(now)
            row=self.db.execute('SELECT j.state,j.claim_digest,w.id,w.payload,w.done FROM jobs j JOIN work w ON j.work=w.id WHERE j.id=?',(key,)).fetchone()
            if not row or row[0]!='running' or row[4] or not hmac.compare_digest(row[1],self.digest(claim)): raise PermissionError('active claim required')
            if sum(json.loads(row[3]))!=result: raise ValueError('incorrect simulated result')
            self.db.execute('UPDATE work SET done=1 WHERE id=?',(row[2],))
            self.db.execute("UPDATE jobs SET state='done',result=?,claim_until=NULL,claim_digest=NULL WHERE id=?",(result,key)); self.log(key,'done'); return result
    def execute(self,key):
        raise PermissionError('use scoped worker claim and finish')
