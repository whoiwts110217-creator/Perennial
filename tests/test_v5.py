import json, os, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph, stored_report, GRAPH_KEY
from monitor import monitor
from regeneration import review_source, stage_source
from encrypted_backup import create_encrypted_backup, recover_encrypted_backup

ROOT = Path(__file__).resolve().parents[1]

class V5(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.db = self.root/'app.db'
        self.token = 'local-test-owner-123456789'; self.p = Perennial(self.db,self.token)
        self.addCleanup(self.p.close)
        self.p.register(self.token,'core',{'kind':'source-text','source':'print("sample")\n'})
        self.snap = self.p.checkpoint(self.token,'core')
        self.p.register(self.token,'ui',{'ready':True})
        self.graph = {'ui':['core'],'core':[]}
    def save(self): return save_graph(self.p,self.token,self.graph)
    def review(self): return review_source(self.p,self.token,'core',self.snap)
    def stage(self, review, path=None, confirm=True, token=None):
        return stage_source(self.p,token or self.token,'core',self.snap,path or self.root/'review.txt',approved_review=review,confirm=confirm)
    def test_graph_restart(self):
        self.save()
        p2=Perennial(self.db,self.token)
        try:
            r=stored_report(p2,self.token); self.assertEqual(r['graph_revision'],1)
            self.assertEqual(r['dependency_order'],['core','ui'])
        finally: p2.close()
    def test_graph_revision_conflict(self):
        self.save()
        with self.assertRaises(PermissionError): self.save()
        self.assertEqual(save_graph(self.p,self.token,self.graph,expected_revision=1)['revision'],2)
    def test_graph_invalid_and_unknown(self):
        for g in ({'core':['core']},{'ghost':[]},{1:[]}):
            with self.assertRaises((ValueError,KeyError)): save_graph(self.p,self.token,g)
        with self.assertRaises(KeyError): stored_report(self.p,self.token)
    def test_graph_auth(self):
        with self.assertRaises(PermissionError): save_graph(self.p,'bad',self.graph)
        self.save()
        with self.assertRaises(PermissionError): stored_report(self.p,'bad')
    def test_graph_corruption(self):
        rec=self.save(); rec['graph']['ui']=[]
        self.p.db.execute('UPDATE meta SET value=? WHERE key=?',(json.dumps(rec),GRAPH_KEY))
        with self.assertRaises(ValueError): stored_report(self.p,self.token)
    def test_monitor_change_and_stop(self):
        self.save(); stop=threading.Event(); events=[]
        def emit(e):
            events.append(e)
            if len(events)==1: self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
            else: stop.set()
        n=monitor(self.p,self.token,stop,emit,interval=.05,max_samples=10)
        self.assertEqual(n,2); self.assertFalse(events[1]['report']['components']['ui']['available'])
        self.assertFalse(events[1]['report']['automatic_repair'])
    def test_monitor_readonly_and_deduplicated(self):
        self.save(); before=self.p.journal(self.token); events=[]
        self.assertEqual(monitor(self.p,self.token,threading.Event(),events.append,interval=.05,max_samples=3),3)
        self.assertEqual(len(events),1); self.assertEqual(self.p.journal(self.token),before)
    def test_monitor_pre_stopped(self):
        stop=threading.Event(); stop.set()
        self.assertEqual(monitor(self.p,self.token,stop,lambda _: self.fail('unexpected sample')),0)
    def test_monitor_separate_process(self):
        self.save()
        raw=subprocess.check_output([sys.executable,str(ROOT/'monitor.py'),'--db',str(self.db),'--samples','2','--interval','.05'],env={**os.environ,'PERENNIAL_OWNER_TOKEN':self.token},text=True,timeout=10)
        rows=list(map(json.loads,raw.splitlines())); self.assertEqual(rows[-1]['samples'],2)
        self.assertEqual(rows[0]['report']['graph_revision'],1)
    def test_stage_exact_bytes_no_execution(self):
        review=self.review(); self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
        r=self.stage(review); self.assertFalse(r['executed']); self.assertFalse(r['installed'])
        self.assertEqual((self.root/'review.txt').read_text(),'print("sample")\n')
        self.assertFalse(self.p.status(self.token,'core')['integrity_ok'])
    def test_stage_no_overwrite(self):
        review=self.review(); self.stage(review)
        with self.assertRaises(FileExistsError): self.stage(review)
    def test_stage_approval_required(self):
        r=self.review()
        for kw in ({'confirm':False},{'token':'bad'}):
            with self.assertRaises(PermissionError): self.stage(r,**kw)
        with self.assertRaises(PermissionError): self.stage({**r,'source_sha256':'0'*64})
        self.assertFalse((self.root/'review.txt').exists())
    def test_stage_stale_or_stopped(self):
        r=self.review(); self.p.write(self.token,'core',{'new':True})
        with self.assertRaises(PermissionError): self.stage(r)
        self.p.set_mode(self.token,'core','stopped')
        with self.assertRaises(PermissionError): self.review()
    def test_stage_rejects_executable_destination(self):
        with self.assertRaises(ValueError): self.stage(self.review(),self.root/'run.py')
    def test_stage_corrupt_checkpoint(self):
        r=self.review(); self.p.db.execute('UPDATE snapshots SET state=? WHERE id=?',(b'broken',self.snap))
        with self.assertRaises(ValueError): self.stage(r)
    def test_graph_survives_encrypted_recovery(self):
        self.save(); key=os.urandom(32); path=self.root/'backup.penc'
        result=create_encrypted_backup(self.p,self.token,key,path)
        dst=self.root/'recovery.db'
        recover_encrypted_backup(path,dst,self.token,key,expected_package_sha256=result['package_sha256'],acknowledge_historical_state=True)
        p2=Perennial(dst,self.token)
        try:
            r=stored_report(p2,self.token); self.assertEqual(r['graph_revision'],1)
            self.assertTrue(all(x['mode']=='stopped' for x in r['components'].values()))
        finally: p2.close()
