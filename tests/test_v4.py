from contextlib import closing
import json, os, secrets, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from perennial import Perennial
from dependencies import dependency_report
from encrypted_backup import create_encrypted_backup
from redundancy import replicate, recover_from_replicas
from live_cooperation import request_review, _call

ROOT = Path(__file__).resolve().parents[1]

class V4(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.token = 'owner-' + secrets.token_hex(16)
        self.key = os.urandom(32); self.db = self.root/'primary.db'
        self.p = Perennial(self.db, self.token); self.addCleanup(self.p.close)
        for n in ('store','api','ui'):
            self.p.register(self.token, n, {'private':'do not send', 'n':n})
            self.p.checkpoint(self.token,n)
        self.graph = {'ui':['api'],'api':['store'],'store':[]}

    def corrupt(self,n):
        self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken',n))

    def report(self,g=None):
        return dependency_report(self.p,self.token,self.graph if g is None else g)

    def backup(self):
        path=self.root/'original.penc'
        sha=create_encrypted_backup(self.p,self.token,self.key,path)['package_sha256']
        return path,sha

    def copy(self, path, sha, name='replica.penc', confirm=True):
        dst=self.root/name
        replicate(self.p,self.token,self.key,path,dst,sha,confirm=confirm)
        return dst

    def recover(self, paths, sha, ack=True):
        return recover_from_replicas(paths,self.root/'restored.db',self.token,self.key,expected_sha256=sha,acknowledge_historical_state=ack)

    def test_dependency_order(self):
        r=self.report(); self.assertEqual(r['dependency_order'],['store','api','ui'])
        self.assertTrue(all(x['available'] for x in r['components'].values()))

    def test_multiple_failures(self):
        self.corrupt('store'); self.corrupt('api'); r=self.report()
        self.assertEqual(r['repair_review_order'],['store','api'])
        self.assertEqual(r['components']['ui']['blocked_by'],['api'])
        self.assertFalse(r['components']['ui']['available']); self.assertTrue(r['components']['ui']['healthy'])
        self.assertFalse(r['automatic_repair'])

    def test_stopped_dependency(self):
        self.p.set_mode(self.token,'store','stopped'); self.corrupt('store'); r=self.report()
        self.assertEqual(r['repair_review_order'],[]); self.assertFalse(r['components']['ui']['available'])

    def test_dormant_dependency(self):
        self.p.set_mode(self.token,'store','dormant'); self.assertFalse(self.report()['components']['api']['available'])

    def test_graph_rejections(self):
        for graph in ({'api':['ui'],'ui':['api']},{'api':['missing']},{'api':['api']},{'api':['store','store'],'store':[]},{}):
            with self.subTest(graph=graph), self.assertRaises(ValueError): self.report(graph)

    def test_graph_auth(self):
        with self.assertRaises(PermissionError): dependency_report(self.p,'wrong',self.graph)

    def test_deleted_component(self):
        self.p.purge(self.token,'store',confirm=True)
        with self.assertRaises(KeyError): self.report()

    def test_replica_bytes_and_no_overwrite(self):
        path,sha=self.backup(); replica=self.copy(path,sha)
        self.assertEqual(replica.read_bytes(),path.read_bytes())
        with self.assertRaises(FileExistsError): self.copy(path,sha)

    def test_replica_confirmation_and_hash(self):
        path,sha=self.backup()
        with self.assertRaises(PermissionError): self.copy(path,sha,confirm=False)
        with self.assertRaises(PermissionError): self.copy(path,'0'*64)
        self.assertFalse((self.root/'replica.penc').exists())

    def test_replica_wrong_owner(self):
        path,sha=self.backup()
        with self.assertRaises(PermissionError): replicate(self.p,'wrong',self.key,path,self.root/'r.penc',sha,confirm=True)

    def test_replica_fallback_after_multiple_losses(self):
        path,sha=self.backup(); second=self.copy(path,sha); third=self.copy(path,sha,'third.penc')
        path.unlink(); second.write_bytes(b'broken')
        self.p.close(); self.db.unlink()
        r=self.recover([path,second,third],sha)
        self.assertEqual(r['source'],str(third)); self.assertEqual(len(r['rejected']),2)
        restored=Perennial(self.root/'restored.db',self.token)
        try:
            self.assertEqual(restored.read(self.token,'store')['n'],'store')
            self.assertTrue(all(restored.status(self.token,n)['mode']=='stopped' for n in self.graph))
        finally: restored.close()

    def test_replica_never_uses_different_version(self):
        path,sha=self.backup(); other=self.root/'other.penc'
        self.p.write(self.token,'store',{'revision':2}); create_encrypted_backup(self.p,self.token,self.key,other)
        path.unlink()
        with self.assertRaises(ValueError): self.recover([path,other],sha)
        self.assertFalse((self.root/'restored.db').exists())

    def test_replica_ack_required(self):
        path,sha=self.backup()
        with self.assertRaises(PermissionError): self.recover([path],sha,ack=False)

    def start_lb(self):
        env={**os.environ,'LB_WORKER_TOKEN':secrets.token_hex(32)}
        db=self.root/'lb.db'
        credential=subprocess.check_output([sys.executable,str(ROOT/'life_bringer_v3/local_api.py'),'register','--db',str(db),'--peer','perennial'],text=True,env=env).strip()
        proc=subprocess.Popen([sys.executable,str(ROOT/'diagnostic_service.py'),'--db',str(db)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        def stop():
            if proc.poll() is None: proc.terminate()
            proc.communicate(timeout=5)
        self.addCleanup(stop)
        port=json.loads(proc.stdout.readline())['port']
        return port,credential,db

    def test_real_process_review(self):
        port,credential,db=self.start_lb(); self.corrupt('store'); self.corrupt('api')
        before=self.p.journal(self.token)
        r=request_review(self.p,self.token,self.graph,port=port,peer='perennial',credential=credential,confirm=True)
        self.assertEqual(r['review']['unhealthy'],2); self.assertEqual(r['review']['reviewed'],3)
        self.assertFalse(r['review']['repair_authorized']); self.assertIn('Hello',r['greeting'])
        self.assertEqual(self.p.journal(self.token),before); self.assertFalse(self.report()['components']['store']['healthy'])
        with closing(sqlite3.connect(db)) as c: self.assertEqual(c.execute('SELECT count(*) FROM work').fetchone()[0],0)

    def test_review_unauthorized(self):
        port,credential,db=self.start_lb(); self.corrupt('store')
        with self.assertRaises(PermissionError): request_review(self.p,self.token,self.graph,port=port,peer='perennial',credential='wrong',confirm=True)
        with self.assertRaises(PermissionError): request_review(self.p,self.token,self.graph,port=port,peer='perennial',credential=credential)

    def test_healthy_and_stopped_no_contact(self):
        self.assertIsNone(request_review(self.p,self.token,self.graph,port=0,peer='p',credential='none',confirm=True))
        self.p.set_mode(self.token,'store','stopped'); self.corrupt('store')
        self.assertIsNone(request_review(self.p,self.token,self.graph,port=0,peer='p',credential='none',confirm=True))

    def test_service_rejects_extra_fields(self):
        port,credential,db=self.start_lb()
        for fields in ({'flags':[True], 'operation':'diagnostic_review','state':'private'}, {'flags':[1], 'operation':'diagnostic_review'}, {'flags':[True], 'operation':'repair'}):
            with self.subTest(fields=fields), self.assertRaises(RuntimeError): _call(port,'diagnostic-review','perennial',credential,**fields)

if __name__=='__main__': unittest.main()
