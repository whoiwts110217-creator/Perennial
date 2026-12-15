import sqlite3, tempfile, unittest
from pathlib import Path
from perennial import Perennial
from validated_repair import review_repair, apply_repair, parse, execute_restricted

class V6(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.token='owner-test-123456789'; self.p=Perennial(Path(t.name)/'db',self.token); self.addCleanup(self.p.close)
        self.good={'kind':'source-text','source':'def transform(x):\n    return x + 1\n'}
        self.bad={'kind':'source-text','source':'def transform(x):\n    return x + 2\n'}
        self.p.register(self.token,'core',self.good); self.snap=self.p.checkpoint(self.token,'core')
        self.p.write(self.token,'core',self.bad); self.p.set_mode(self.token,'core','dormant')
        self.cases=[[0,1],[3,4]]
    def review(self): return review_repair(self.p,self.token,'core',self.snap,self.cases)
    def apply(self, r, **kw): return apply_repair(self.p,kw.pop('token',self.token),'core',self.snap,self.cases,approved_review=r,**{'confirm':True,**kw})
    def test_repair_and_rollback(self):
        r=self.apply(self.review()); self.assertEqual(self.p.read(self.token,'core'),self.good); self.assertEqual(r['mode'],'dormant'); self.assertFalse(r['resumed'])
        old=r['rollback_checkpoint']; cases=[[0,2],[3,5]]; plan=review_repair(self.p,self.token,'core',old,cases)
        apply_repair(self.p,self.token,'core',old,cases,approved_review=plan,confirm=True)
        self.assertEqual(self.p.read(self.token,'core'),self.bad)
    def test_wrong_behavior(self):
        with self.assertRaises(ValueError): review_repair(self.p,self.token,'core',self.snap,[[0,2],[3,5]])
    def test_no_approval(self):
        r=self.review()
        with self.assertRaises(PermissionError): self.apply(r,confirm=False)
        self.assertEqual(self.p.read(self.token,'core'),self.bad)
    def test_wrong_owner(self):
        with self.assertRaises(PermissionError): self.apply(self.review(),token='unauthorized')
    def test_active_or_stopped(self):
        for mode in ['active','stopped']:
            self.p.set_mode(self.token,'core',mode)
            with self.assertRaises(PermissionError): self.review()
    def test_stale_revision(self):
        r=self.review(); self.p.set_mode(self.token,'core','active'); self.p.set_mode(self.token,'core','dormant')
        with self.assertRaises(PermissionError): self.apply(r)
    def test_stale_raw_corruption(self):
        r=self.review(); self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
        with self.assertRaises(PermissionError): self.apply(r)
    def test_recover_corruption(self):
        self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
        r=self.apply(self.review()); self.assertIsNone(r['rollback_checkpoint']); self.assertEqual(self.p.read(self.token,'core'),self.good)
    def test_replay_rejected(self):
        r=self.review(); self.apply(r)
        with self.assertRaises((PermissionError,ValueError)): self.apply(r)
    def test_atomic_failure(self):
        r=self.review(); before=self.p.checkpoints(self.token,'core')
        self.p.db.execute("CREATE TRIGGER reject_repair BEFORE INSERT ON events WHEN NEW.action='validated_repair' BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.apply(r)
        self.assertEqual(self.p.read(self.token,'core'),self.bad); self.assertEqual(self.p.checkpoints(self.token,'core'),before)
    def test_reject_arbitrary_python(self):
        for source in ['import os\ndef transform(x): return x','def transform(x): return __import__("os")','def transform(x): return x**2','def transform(x): return x.real','@print\ndef transform(x): return x','def transform(x=1): return x','def transform(x): return True','def transform(x): return [x]']:
            with self.subTest(source=source), self.assertRaises(ValueError): parse(source.encode())
    def test_limits(self):
        expr=parse(b'def transform(x): return x * x')
        with self.assertRaises(ValueError): execute_restricted(expr,1001)
        with self.assertRaises(ValueError): execute_restricted(expr,True)
        with self.assertRaises(ValueError): self.review_with([[0,1],[0,1]])
    def review_with(self,cases): return review_repair(self.p,self.token,'core',self.snap,cases)
    def test_corrupt_checkpoint(self):
        self.p.db.execute('UPDATE snapshots SET state=? WHERE id=?',(b'broken',self.snap))
        with self.assertRaises(ValueError): self.review()
