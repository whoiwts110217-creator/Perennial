import sqlite3
import tempfile
import unittest
from pathlib import Path
from perennial import Perennial, encode, digest

TOKEN = 'sandbox-owner-test-token'

class TestPerennial(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'state.db'
        self.now = 1000
        self.p = Perennial(self.path, TOKEN, clock=lambda: self.now)
        self.p.register(TOKEN, 'sim', {'progress': 1})
        self.s = self.p.checkpoint(TOKEN, 'sim')
    def tearDown(self):
        self.p.close()
        self.tmp.cleanup()
    def plan(self):
        return self.p.plan_restore(TOKEN, 'sim', self.s)['approval']
    def test_register_read(self):
        self.assertEqual(self.p.read(TOKEN, 'sim'), {'progress':1})
    def test_owner_required(self):
        with self.assertRaises(PermissionError): self.p.write('wrong', 'sim', {})
    def test_wrong_owner_restart(self):
        with self.assertRaises(PermissionError): Perennial(self.path, 'wrong-but-long-token')
    def test_restart(self):
        self.p.write(TOKEN, 'sim', {'progress':2})
        self.p.close(); self.p = Perennial(self.path, TOKEN, clock=lambda:self.now)
        self.assertEqual(self.p.read(TOKEN,'sim'), {'progress':2})
        self.p.confirm_restore(TOKEN,self.plan())
        self.assertEqual(self.p.read(TOKEN,'sim'), {'progress':1})
    def test_restore_preserves_current(self):
        self.p.write(TOKEN,'sim',{'progress':2})
        self.p.confirm_restore(TOKEN,self.plan())
        previous=self.p.db.execute("SELECT id FROM snapshots WHERE label='before_restore'").fetchone()[0]
        self.p.confirm_restore(TOKEN,self.p.plan_restore(TOKEN,'sim',previous)['approval'])
        self.assertEqual(self.p.read(TOKEN,'sim'),{'progress':2})
    def test_no_automatic_restore(self):
        self.p.write(TOKEN,'sim',{'progress':2}); self.plan()
        self.assertEqual(self.p.read(TOKEN,'sim'),{'progress':2})
    def test_approval_single_use(self):
        a=self.plan(); self.p.confirm_restore(TOKEN,a)
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
    def test_expiry(self):
        a=self.plan(); self.now+=60
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
    def test_stale_plan(self):
        a=self.plan(); self.p.write(TOKEN,'sim',{})
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
    def test_wrong_application(self):
        self.p.register(TOKEN,'other',{})
        with self.assertRaises(KeyError): self.p.plan_restore(TOKEN,'other',self.s)
    def test_corruption_detection_and_recovery(self):
        self.p.db.execute("UPDATE apps SET state=? WHERE id='sim'",(b'broken',))
        self.assertFalse(self.p.status(TOKEN,'sim')['integrity_ok'])
        with self.assertRaises(ValueError): self.p.read(TOKEN,'sim')
        self.p.confirm_restore(TOKEN,self.plan())
        self.assertTrue(self.p.status(TOKEN,'sim')['integrity_ok'])
    def test_corrupt_snapshot_rejected(self):
        self.p.db.execute('UPDATE snapshots SET state=? WHERE id=?',(b'bad',self.s))
        with self.assertRaises(ValueError): self.plan()
    def test_corrupt_snapshot_after_plan(self):
        a=self.plan(); self.p.db.execute('UPDATE snapshots SET state=? WHERE id=?',(b'bad',self.s))
        with self.assertRaises(ValueError): self.p.confirm_restore(TOKEN,a)
    def test_dormancy_persists(self):
        self.p.set_mode(TOKEN,'sim','dormant'); self.p.close(); self.p=Perennial(self.path,TOKEN)
        self.assertEqual(self.p.status(TOKEN,'sim')['mode'],'dormant')
        with self.assertRaises(PermissionError): self.p.write(TOKEN,'sim',{})
        self.p.set_mode(TOKEN,'sim','active'); self.p.write(TOKEN,'sim',{})
    def test_shutdown_revokes(self):
        a=self.plan(); self.p.set_mode(TOKEN,'sim','stopped')
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
        with self.assertRaises(PermissionError): self.plan()
    def test_dormant_restore_does_not_resume(self):
        self.p.set_mode(TOKEN,'sim','dormant'); self.p.confirm_restore(TOKEN,self.plan())
        self.assertEqual(self.p.status(TOKEN,'sim')['mode'],'dormant')
    def test_delete_requires_confirmation(self):
        with self.assertRaises(PermissionError): self.p.purge(TOKEN,'sim')
    def test_purge_revokes_and_removes(self):
        a=self.plan(); self.p.purge(TOKEN,'sim',confirm=True)
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
        with self.assertRaises(KeyError): self.p.read(TOKEN,'sim')
        self.assertEqual(self.p.db.execute('SELECT count(*) FROM snapshots').fetchone()[0],0)
        with self.assertRaises(sqlite3.IntegrityError): self.p.register(TOKEN,'sim',{})
    def test_journal_append_only(self):
        with self.assertRaises(sqlite3.IntegrityError): self.p.db.execute('DELETE FROM events')
        with self.assertRaises(sqlite3.IntegrityError): self.p.db.execute("UPDATE events SET action='changed'")
        self.assertEqual(len(self.p.journal(TOKEN)),2)
    def test_atomic_restore_failure(self):
        self.p.write(TOKEN,'sim',{'progress':2}); a=self.plan()
        self.p.db.execute("CREATE TRIGGER fail_restore BEFORE UPDATE OF state ON apps BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.p.confirm_restore(TOKEN,a)
        self.assertEqual(self.p.read(TOKEN,'sim'),{'progress':2})
        self.assertEqual(self.p.db.execute('SELECT count(*) FROM snapshots').fetchone()[0],1)
    def test_cancel_approval(self):
        a=self.plan(); self.assertTrue(self.p.cancel_restore(TOKEN,a))
        self.assertFalse(self.p.cancel_restore(TOKEN,a))
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
    def test_target_hash_binding(self):
        a=self.plan(); data=encode({'changed':True})
        self.p.db.execute('UPDATE snapshots SET state=?,hash=? WHERE id=?',(data,digest(data),self.s))
        with self.assertRaises(PermissionError): self.p.confirm_restore(TOKEN,a)
    def test_checkpoint_listing(self):
        self.assertEqual(self.p.checkpoints(TOKEN,'sim')[0]['id'],self.s)
        self.p.register(TOKEN,'other',{})
        self.assertEqual(self.p.checkpoints(TOKEN,'other'),[])
    def test_size_limit(self):
        with self.assertRaises(ValueError): encode('x'*1_000_001)
    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError): encode(float('nan'))

if __name__=='__main__': unittest.main()
