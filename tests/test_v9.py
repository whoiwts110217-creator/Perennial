import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph
from group_repair import review_group, apply_group
from durable_receiver import Receiver
from ecosystem import export_health


class GroupRepair(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.token='owner-test-123456789'; self.p=Perennial(Path(t.name)/'db',self.token); self.addCleanup(self.p.close)
        self.graph={'ui':['api'],'api':['core'],'core':[]}
        self.good={'kind':'source-text','source':'def transform(x): return x + 1'}
        self.bad={'kind':'source-text','source':'def transform(x): return x + 2'}
        self.requests={}
        for n in self.graph:
            self.p.register(self.token,n,self.good)
            snap=self.p.checkpoint(self.token,n)
            if n!='ui':
                self.requests[n]={'checkpoint':snap,'vectors':[[0,1],[4,5]],'validator':'restricted-arithmetic-v1'}
                self.p.write(self.token,n,self.bad)
            self.p.set_mode(self.token,n,'dormant')
        save_graph(self.p,self.token,self.graph)
    def review(self): return review_group(self.p,self.token,self.requests)
    def apply(self, plan, **kw):
        return apply_group(self.p,kw.pop('token',self.token),self.requests,approved_review=plan,**{'confirm':True,**kw})
    def test_group_and_reverse(self):
        plan=self.review(); self.assertEqual(plan['affected'],['core','api','ui'])
        result=self.apply(plan); self.assertTrue(result['complete_rollback_available']); self.assertFalse(result['resumed'])
        for r in result['repairs']:
            n=r['component']; self.assertEqual(self.p.read(self.token,n),self.good); self.assertEqual(r['mode'],'dormant')
            self.requests[n]['checkpoint']=r['rollback_checkpoint']; self.requests[n]['vectors']=[[0,2],[4,6]]
        self.apply(self.review())
        for n in self.requests: self.assertEqual(self.p.read(self.token,n),self.bad)
    def test_second_repair_failure_atomic(self):
        plan=self.review(); before=self.p.journal(self.token); snapshots={n:self.p.checkpoints(self.token,n) for n in self.requests}
        self.p.db.execute("CREATE TRIGGER fail_second BEFORE INSERT ON events WHEN NEW.action='validated_repair' AND NEW.app='api' BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.apply(plan)
        self.assertEqual(self.p.journal(self.token),before)
        for n in self.requests:
            self.assertEqual(self.p.read(self.token,n),self.bad); self.assertEqual(self.p.checkpoints(self.token,n),snapshots[n])
    def test_active_transitive_dependent_rejected(self):
        self.p.set_mode(self.token,'ui','active')
        with self.assertRaises(PermissionError): self.review()
    def test_stopped_dependent_unchanged(self):
        self.p.set_mode(self.token,'ui','stopped'); before=self.p.status(self.token,'ui'); self.apply(self.review()); self.assertEqual(before,self.p.status(self.token,'ui'))
    def test_stopped_selected_rejected(self):
        self.p.set_mode(self.token,'core','stopped')
        with self.assertRaises(PermissionError): self.review()
    def test_stale_graph(self):
        plan=self.review(); save_graph(self.p,self.token,self.graph,expected_revision=1)
        with self.assertRaises(PermissionError): self.apply(plan)
    def test_stale_dependency(self):
        plan=self.review(); self.p.set_mode(self.token,'ui','stopped')
        with self.assertRaises(PermissionError): self.apply(plan)
    def test_stale_raw_bytes(self):
        plan=self.review(); self.p.db.execute("UPDATE apps SET state=? WHERE id='api'",(b'damaged',))
        with self.assertRaises(PermissionError): self.apply(plan)
    def test_wrong_owner_or_confirmation(self):
        plan=self.review()
        with self.assertRaises(PermissionError): self.apply(plan,token='wrong')
        with self.assertRaises(PermissionError): self.apply(plan,confirm=False)
    def test_one_bad_candidate_prevents_group(self):
        self.requests['api']['vectors']=[[0,7],[4,8]]
        with self.assertRaises(ValueError): self.review()
        self.assertEqual(self.p.read(self.token,'core'),self.bad)
    def test_corrupt_prior_not_rollbackable(self):
        self.p.db.execute("UPDATE apps SET state=? WHERE id='core'",(b'damaged',))
        result=self.apply(self.review()); self.assertFalse(result['complete_rollback_available']); self.assertIsNone(result['repairs'][0]['rollback_checkpoint'])
    def test_replay_rejected(self):
        plan=self.review(); self.apply(plan)
        with self.assertRaises((PermissionError,ValueError)): self.apply(plan)


class History(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); root=Path(t.name)
        self.token='owner-test-123456789'; self.p=Perennial(root/'app',self.token); self.addCleanup(self.p.close)
        self.p.register(self.token,'private-name',{'private-data':1}); save_graph(self.p,self.token,{'private-name':[]})
        self.key=b'k'*32; self.path=root/'inbox'; self.now=1000
        self.r=Receiver(self.path,self.key,create=True,clock=lambda:self.now); self.addCleanup(lambda:self.r.close())
    def send(self): return export_health(self.p,self.token,self.key,confirm=True,clock=lambda:self.now)
    def restart(self): self.r.close(); self.r=Receiver(self.path,self.key,clock=lambda:self.now)
    def test_history_restart_and_page(self):
        self.r.accept(self.send()); self.now+=1; self.r.accept(self.send()); self.restart()
        result=self.r.history(limit=1); self.assertEqual(result['accepted'],2); self.assertEqual(result['reports'][0]['sequence'],1)
        self.assertEqual(self.r.history(after=1)['reports'][0]['sequence'],2); self.assertEqual(result['unavailable_earlier_count'],0)
        self.assertNotIn('private',str(result))
    def test_rejected_not_recorded(self):
        e=self.send(); self.r.accept(e)
        with self.assertRaises(PermissionError): self.r.accept(e)
        self.assertEqual(len(self.r.history()['reports']),1)
    def test_old_inbox_migration_no_fabrication(self):
        self.r.accept(self.send()); self.r.db.execute('DROP TABLE health_history'); self.restart()
        self.assertEqual(self.r.history()['unavailable_earlier_count'],1); self.assertEqual(self.r.history()['reports'],[])
        self.now+=1; self.r.accept(self.send()); result=self.r.history(); self.assertEqual(result['first_recorded_sequence'],2); self.assertEqual(result['unavailable_earlier_count'],1)
    def test_history_transaction_rollback(self):
        self.r.db.execute("CREATE TRIGGER fail_history BEFORE INSERT ON health_history BEGIN SELECT RAISE(ABORT,'injected'); END")
        e=self.send()
        with self.assertRaises(sqlite3.IntegrityError): self.r.accept(e)
        self.assertEqual(self.r.status()['accepted'],0); self.assertEqual(self.r.history()['reports'],[])
        self.r.db.execute('DROP TRIGGER fail_history'); self.r.accept(e); self.assertEqual(self.r.status()['accepted'],1)
    def test_bounds(self):
        for kw in ({'limit':0},{'limit':501},{'after':-1},{'after':True}):
            with self.assertRaises(ValueError): self.r.history(**kw)
    def test_wrong_key_does_not_migrate(self):
        self.r.db.execute('DROP TABLE health_history')
        with self.assertRaises(PermissionError): Receiver(self.path,b'x'*32)
        self.assertIsNone(self.r.db.execute("SELECT name FROM sqlite_master WHERE name='health_history'").fetchone())
