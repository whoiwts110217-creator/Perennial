import json
import os
import tempfile
import unittest
from pathlib import Path
from perennial import Perennial
from backup import create_backup, inspect_backup, recover_backup, _sign, _canonical

TOKEN = 'sandbox-owner-test-token'
KEY = bytes(range(32))

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.primary = self.root/'primary.db'
        self.backup = self.root/'backup.pbackup'
        self.dest = self.root/'recovered.db'
        self.p = Perennial(self.primary, TOKEN)
        self.p.register(TOKEN, 'sim', {'progress': 1})
        self.snap = self.p.checkpoint(TOKEN, 'sim')
    def tearDown(self):
        if self.p is not None: self.p.close()
        self.tmp.cleanup()
    def make(self):
        return create_backup(self.p, TOKEN, KEY, self.backup)
    def recover(self, **kw):
        args = dict(expected_package_sha256=inspect_backup(self.backup, KEY)['package_sha256'], acknowledge_historical_state=True)
        args.update(kw)
        return recover_backup(self.backup, self.dest, TOKEN, KEY, **args)
    def test_database_loss_drill(self):
        self.p.write(TOKEN,'sim',{'progress':2}); self.make()
        self.p.close(); self.p=None; self.primary.unlink()
        self.recover()
        r=Perennial(self.dest,TOKEN)
        try:
            self.assertEqual(r.read(TOKEN,'sim'),{'progress':2})
            self.assertEqual(r.status(TOKEN,'sim')['mode'],'stopped')
            self.assertEqual(r.checkpoints(TOKEN,'sim')[0]['id'],self.snap)
            self.assertEqual(r.journal(TOKEN)[-1]['action'],'backup_recovered')
            with self.assertRaises(PermissionError): r.write(TOKEN,'sim',{})
            r.set_mode(TOKEN,'sim','active'); r.write(TOKEN,'sim',{'progress':3})
        finally: r.close()
    def test_wrong_owner_export(self):
        with self.assertRaises(PermissionError): create_backup(self.p,'wrong',KEY,self.backup)
        self.assertFalse(self.backup.exists())
    def test_wrong_key(self):
        self.make()
        with self.assertRaises(PermissionError): inspect_backup(self.backup,b'X'*32)
    def test_weak_key(self):
        with self.assertRaises(ValueError): create_backup(self.p,TOKEN,b'weak',self.backup)
    def test_tampered_manifest(self):
        self.make(); e=json.loads(self.backup.read_bytes()); e['manifest']['database_sha256']='0'*64
        self.backup.write_bytes(_canonical(e))
        with self.assertRaises(PermissionError): inspect_backup(self.backup,KEY)
    def test_signed_bad_checksum(self):
        self.make(); e=json.loads(self.backup.read_bytes()); e['manifest']['database_sha256']='0'*64
        e['hmac_sha256']=_sign(e['manifest'],KEY); self.backup.write_bytes(_canonical(e))
        with self.assertRaises(ValueError): inspect_backup(self.backup,KEY)
    def test_version_rejected(self):
        self.make(); e=json.loads(self.backup.read_bytes()); e['manifest']['schema']=99
        e['hmac_sha256']=_sign(e['manifest'],KEY); self.backup.write_bytes(_canonical(e))
        with self.assertRaises(ValueError): inspect_backup(self.backup,KEY)
    def test_no_overwrite_backup(self):
        self.backup.write_bytes(b'keep')
        with self.assertRaises(FileExistsError): self.make()
        self.assertEqual(self.backup.read_bytes(),b'keep')
    def test_no_overwrite_recovery(self):
        self.make(); self.dest.write_bytes(b'keep')
        with self.assertRaises(FileExistsError): self.recover()
        self.assertEqual(self.dest.read_bytes(),b'keep')
    def test_sidecar_rejected(self):
        self.make(); Path(str(self.dest)+'-wal').touch()
        with self.assertRaises(FileExistsError): self.recover()
        self.assertFalse(self.dest.exists())
    def test_acknowledgment_required(self):
        self.make()
        with self.assertRaises(PermissionError): self.recover(acknowledge_historical_state=False)
        self.assertFalse(self.dest.exists())
    def test_exact_package_approval(self):
        self.make()
        with self.assertRaises(PermissionError): self.recover(expected_package_sha256='0'*64)
    def test_wrong_owner_recovery(self):
        m=self.make()
        with self.assertRaises(PermissionError): recover_backup(self.backup,self.dest,'wrong',KEY,expected_package_sha256=m['package_sha256'],acknowledge_historical_state=True)
        self.assertFalse(self.dest.exists())
    def test_approvals_not_recovered(self):
        a=self.p.plan_restore(TOKEN,'sim',self.snap)['approval']; self.make(); self.recover()
        r=Perennial(self.dest,TOKEN)
        try:
            r.set_mode(TOKEN,'sim','active')
            with self.assertRaises(PermissionError): r.confirm_restore(TOKEN,a)
            self.assertEqual(r.db.execute('SELECT count(*) FROM plans').fetchone()[0],0)
        finally: r.close()
        self.p.confirm_restore(TOKEN,a) # original approval unaffected by exporting
    def test_tombstones_and_modes(self):
        self.p.register(TOKEN,'gone',{}); self.p.purge(TOKEN,'gone',confirm=True)
        self.p.register(TOKEN,'stopped',{}); self.p.set_mode(TOKEN,'stopped','stopped')
        self.p.set_mode(TOKEN,'sim','dormant'); self.make(); self.recover()
        r=Perennial(self.dest,TOKEN)
        try:
            with self.assertRaises(KeyError): r.read(TOKEN,'gone')
            self.assertEqual(r.status(TOKEN,'stopped')['mode'],'stopped')
            self.assertEqual(r.status(TOKEN,'sim')['mode'],'dormant')
        finally: r.close()
    def test_corrupt_live_state_rejected(self):
        self.p.db.execute("UPDATE apps SET state=x'00'")
        with self.assertRaises(ValueError): self.make()
        self.assertFalse(self.backup.exists())
    def test_corrupt_checkpoint_rejected(self):
        self.p.db.execute("UPDATE snapshots SET state=x'00'")
        with self.assertRaises(ValueError): self.make()
    def test_point_in_time_backup(self):
        self.make(); self.p.write(TOKEN,'sim',{'progress':99}); self.recover()
        r=Perennial(self.dest,TOKEN)
        try: self.assertEqual(r.read(TOKEN,'sim'),{'progress':1})
        finally: r.close()

if __name__=='__main__': unittest.main()
