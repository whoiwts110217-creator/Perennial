import os
import tempfile
import unittest
from pathlib import Path
from perennial import Perennial
from encrypted_backup import create_encrypted_backup, inspect_encrypted_backup, recover_encrypted_backup
from retention import inventory, retention_candidates, delete_candidate
from health import health_report, propose_repair


class V3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.token = 'test-owner-not-production'
        self.key = os.urandom(32)
        self.p = Perennial(self.root/'primary.db', self.token)
        self.addCleanup(self.p.close)
        self.p.register(self.token, 'demo', {'secret': 'unique-secret-state'})
        self.snap = self.p.checkpoint(self.token, 'demo')
        self.backups = self.root/'backups'
        self.backups.mkdir()

    def backup(self, name='a.penc'):
        path = self.backups/name
        result = create_encrypted_backup(self.p, self.token, self.key, path)
        return path, result['package_sha256']

    def recover(self, path, checksum, **kwargs):
        return recover_encrypted_backup(path, self.root/'restored.db', kwargs.get('token', self.token),
                                        self.key, expected_package_sha256=checksum,
                                        acknowledge_historical_state=kwargs.get('ack', True))

    def test_encrypted_roundtrip_stopped(self):
        path, checksum = self.backup()
        self.assertNotIn(b'unique-secret-state', path.read_bytes())
        self.assertEqual(inspect_encrypted_backup(path, self.key)['package_sha256'], checksum)
        self.assertEqual(self.recover(path, checksum)['started_apps'], 0)
        restored = Perennial(self.root/'restored.db', self.token)
        try:
            self.assertEqual(restored.status(self.token, 'demo')['mode'], 'stopped')
            self.assertEqual(restored.read(self.token, 'demo'), {'secret':'unique-secret-state'})
        finally: restored.close()

    def test_random_nonce(self):
        self.assertNotEqual(self.backup('a.penc')[1], self.backup('b.penc')[1])

    def test_wrong_key(self):
        path, _ = self.backup()
        with self.assertRaises(PermissionError): inspect_encrypted_backup(path, os.urandom(32))

    def test_tamper(self):
        path, _ = self.backup()
        data = bytearray(path.read_bytes()); data[-1] ^= 1; path.write_bytes(data)
        with self.assertRaises(PermissionError): inspect_encrypted_backup(path, self.key)

    def test_no_overwrite(self):
        path, checksum = self.backup()
        with self.assertRaises(FileExistsError): self.backup()
        self.assertEqual(inspect_encrypted_backup(path, self.key)['package_sha256'], checksum)

    def test_exact_approval(self):
        path, _ = self.backup()
        with self.assertRaises(PermissionError): self.recover(path, '0'*64)
        self.assertFalse((self.root/'restored.db').exists())

    def test_historical_ack(self):
        path, checksum = self.backup()
        with self.assertRaises(PermissionError): self.recover(path, checksum, ack=False)

    def test_owner_required(self):
        path, checksum = self.backup()
        with self.assertRaises(PermissionError): self.recover(path, checksum, token='wrong-owner-token')
        self.assertFalse((self.root/'restored.db').exists())

    def test_encrypted_backup_requires_owner(self):
        with self.assertRaises(PermissionError): create_encrypted_backup(self.p, 'wrong-owner-token', self.key, self.backups/'x.penc')

    def test_inventory_flags_corruption(self):
        self.backup(); (self.backups/'bad.penc').write_bytes(b'bad')
        result = inventory(self.p, self.token, self.key, self.backups)
        self.assertEqual([x['status'] for x in result], ['authenticated','unverified'])

    def test_inventory_requires_owner(self):
        with self.assertRaises(PermissionError): inventory(self.p, 'wrong-owner-token', self.key, self.backups)

    def test_retention(self):
        path, checksum = self.backup(); self.backup('b.penc')
        os.utime(path, ns=(1,1))
        self.assertEqual([x['name'] for x in retention_candidates(self.p, self.token, self.key, self.backups, 1)], ['a.penc'])
        with self.assertRaises(PermissionError): delete_candidate(self.p,self.token,self.key,self.backups,path.name,checksum,keep=1)
        with self.assertRaises(PermissionError): delete_candidate(self.p,self.token,self.key,self.backups,path.name,'bad',keep=1,confirm=True)
        delete_candidate(self.p,self.token,self.key,self.backups,path.name,checksum,keep=1,confirm=True)
        self.assertFalse(path.exists())
        self.assertEqual(len(list(self.backups.iterdir())), 1)
        self.assertEqual(self.p.journal(self.token)[-1]['action'], 'retention_deleted')

    def test_never_delete_last(self):
        path, checksum = self.backup()
        with self.assertRaises(PermissionError): delete_candidate(self.p,self.token,self.key,self.backups,path.name,checksum,keep=1,confirm=True)
        self.assertTrue(path.exists())

    def test_path_escape(self):
        with self.assertRaises(ValueError): delete_candidate(self.p,self.token,self.key,self.backups,'../x.penc','x',confirm=True)

    def test_symlink_skipped(self):
        path, _ = self.backup()
        (self.backups/'link.penc').symlink_to(path)
        self.assertEqual(inventory(self.p,self.token,self.key,self.backups)[1]['status'], 'skipped')

    def corrupt(self):
        self.p.db.execute("UPDATE apps SET state=? WHERE id='demo'", (b'broken',))

    def test_healthy_no_repair(self):
        self.assertTrue(health_report(self.p,self.token,'demo')['healthy'])
        with self.assertRaises(PermissionError): propose_repair(self.p,self.token,'demo')

    def test_corruption_repair(self):
        self.corrupt()
        report = health_report(self.p,self.token,'demo')
        self.assertFalse(report['healthy'])
        self.assertEqual(report['suggested_restore'],self.snap)
        plan = propose_repair(self.p,self.token,'demo')
        self.assertFalse(health_report(self.p,self.token,'demo')['healthy'])
        self.p.confirm_restore(self.token,plan['approval'])
        self.assertTrue(health_report(self.p,self.token,'demo')['healthy'])

    def test_stopped_never_proposes(self):
        self.p.set_mode(self.token,'demo','stopped'); self.corrupt()
        self.assertIsNone(health_report(self.p,self.token,'demo')['suggested_restore'])
        with self.assertRaises(PermissionError): propose_repair(self.p,self.token,'demo')

    def test_bad_checkpoint_excluded(self):
        self.corrupt(); self.p.db.execute('UPDATE snapshots SET state=? WHERE id=?',(b'bad',self.snap))
        report = health_report(self.p,self.token,'demo')
        self.assertEqual(report['damaged_checkpoints'],[self.snap]); self.assertIsNone(report['suggested_restore'])

    def test_health_requires_owner(self):
        with self.assertRaises(PermissionError): health_report(self.p,'wrong-owner-token','demo')

    def test_cooperation_read_only(self):
        from cooperation import assistance_request
        self.assertIsNone(assistance_request(self.p,self.token,'demo'))
        self.corrupt()
        before = self.p.journal(self.token)
        request = assistance_request(self.p,self.token,'demo')
        self.assertFalse(request['execution_authorized'])
        self.assertEqual(request['suggested_checkpoint'], self.snap)
        self.assertEqual(self.p.journal(self.token),before)
        self.assertFalse(health_report(self.p,self.token,'demo')['healthy'])
        self.p.set_mode(self.token,'demo','stopped')
        self.assertIsNone(assistance_request(self.p,self.token,'demo'))

    def test_separate_process_recovery(self):
        import json, subprocess, sys
        path, checksum = self.backup()
        self.p.close()
        (self.root/'primary.db').unlink()
        # Ephemeral test credentials through stdin rather than process arguments.
        code = '''import sys,json
from encrypted_backup import recover_encrypted_backup
from perennial import Perennial
x=json.load(sys.stdin)
recover_encrypted_backup(x['path'],x['dest'],x['token'],bytes.fromhex(x['key']),expected_package_sha256=x['hash'],acknowledge_historical_state=True)
p=Perennial(x['dest'],x['token'])
print(json.dumps({'mode':p.status(x['token'],'demo')['mode'],'state':p.read(x['token'],'demo')}))
p.close()
'''
        args = dict(path=str(path),dest=str(self.root/'restored.db'),token=self.token,key=self.key.hex(),hash=checksum)
        proc = subprocess.run([sys.executable,'-c',code],input=json.dumps(args),text=True,capture_output=True,check=True,timeout=15)
        self.assertEqual(json.loads(proc.stdout),{'mode':'stopped','state':{'secret':'unique-secret-state'}})
