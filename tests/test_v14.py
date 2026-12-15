import hashlib, tempfile, unittest
from pathlib import Path
from bootstrap import BootstrapError
from offline_dependencies import plan_wheels,stage_wheels,digest_plan

class OfflineDependencies(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
        self.source=self.root/'wheels'; self.source.mkdir(); self.dest=self.root/'staged'
        self.name='demo-1.0-py3-none-any.whl'; self.raw=b'fixture wheel bytes, not installable'
        (self.source/self.name).write_bytes(self.raw)
        self.lock={'schema':'perennial.wheel_lock.v1','wheels':[{'filename':self.name,'sha256':hashlib.sha256(self.raw).hexdigest()}]}
    def plan(self): return plan_wheels(self.lock,self.source)
    def test_plan_is_read_only(self):
        p=self.plan(); self.assertFalse(p['installation_authorized']); self.assertFalse(p['dependency_resolution_verified']); self.assertFalse(self.dest.exists())
    def test_stage_exact_bytes(self):
        receipt=stage_wheels(self.lock,self.source,digest_plan(self.plan()),self.dest)
        self.assertEqual((self.dest/self.name).read_bytes(),self.raw); self.assertFalse(receipt['installed']); self.assertIn(self.lock['wheels'][0]['sha256'],(self.dest/'requirements.lock').read_text())
    def test_bad_digest(self):
        self.lock['wheels'][0]['sha256']='0'*64
        with self.assertRaises(BootstrapError): self.plan()
    def test_modified_after_approval(self):
        h=digest_plan(self.plan()); (self.source/self.name).write_bytes(b'changed')
        with self.assertRaises(BootstrapError): stage_wheels(self.lock,self.source,h,self.dest)
        self.assertFalse(self.dest.exists())
    def test_wrong_plan_digest(self):
        with self.assertRaises(BootstrapError): stage_wheels(self.lock,self.source,'0'*64,self.dest)
        self.assertFalse(self.dest.exists())
    def test_missing_wheel(self):
        (self.source/self.name).unlink()
        with self.assertRaises(BootstrapError): self.plan()
    def test_traversal(self):
        self.lock['wheels'][0]['filename']='../'+self.name
        with self.assertRaises(BootstrapError): self.plan()
    def test_url(self):
        self.lock['wheels'][0]['filename']='https://example.com/'+self.name
        with self.assertRaises(BootstrapError): self.plan()
    def test_platform_specific(self):
        self.lock['wheels'][0]['filename']='demo-1.0-cp313-cp313-win_amd64.whl'
        with self.assertRaises(BootstrapError): self.plan()
    def test_source_distribution(self):
        self.lock['wheels'][0]['filename']='demo-1.0.tar.gz'
        with self.assertRaises(BootstrapError): self.plan()
    def test_duplicate_distribution(self):
        self.lock['wheels'].append(dict(self.lock['wheels'][0]))
        with self.assertRaises(BootstrapError): self.plan()
    def test_symlink(self):
        p=self.source/self.name; p.unlink(); other=self.root/'other'; other.write_bytes(self.raw); p.symlink_to(other)
        with self.assertRaises(BootstrapError): self.plan()
    def test_no_overwrite(self):
        self.dest.mkdir(); marker=self.dest/'keep'; marker.write_text('keep')
        with self.assertRaises(FileExistsError): stage_wheels(self.lock,self.source,digest_plan(self.plan()),self.dest)
        self.assertEqual(marker.read_text(),'keep')
    def test_order_independent(self):
        p=self.source/'other-2.0-py3-none-any.whl'; p.write_bytes(b'other'); self.lock['wheels'].append({'filename':p.name,'sha256':hashlib.sha256(b'other').hexdigest()})
        h=digest_plan(self.plan()); self.lock['wheels'].reverse(); self.assertEqual(h,digest_plan(self.plan()))
    def test_unknown_lock_fields(self):
        self.lock['execute']='python evil.py'
        with self.assertRaises(BootstrapError): self.plan()
