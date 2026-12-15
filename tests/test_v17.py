import tempfile, unittest, zipfile, sys
from pathlib import Path
from unittest.mock import patch
from bootstrap import BootstrapError
from project_bootstrap import create, review, restore, inspect_bundle, digest_plan
from python_environment import wheel_plan

class ProjectBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
        self.src=self.root/'src'; self.src.mkdir(); (self.src/'a').write_text('original'); (self.src/'b').write_text('missing')
        self.wheels=self.root/'wheel'; self.wheels.mkdir(); self.lock={'schema':'perennial.wheel_lock.v1','wheels':[]}
        self.env={'schema':'perennial.python_environment.v1','runtime':{},'packages':{'pip':'25.1'},'wheel_lock':self.lock,'wheel_plan_sha256':digest_plan(wheel_plan(self.lock,self.wheels)),'baseline_pip_check':True}
        self.bundle=self.root/'bundle'; self.damaged=self.root/'damaged.zip'; self.dest=self.root/'dest'
        with patch('project_bootstrap.capture_env',return_value=self.env): self.digest=create(self.src,sys.executable,self.lock,self.wheels,self.bundle)['manifest_sha256']
        with zipfile.ZipFile(self.damaged,'w') as z: z.writestr('a','changed'); z.writestr('extra','keep')
    def plan(self): return review(self.bundle,self.digest,self.damaged,['b'])
    def test_review_preserves_changes(self):
        p=self.plan(); self.assertEqual(p['changed_preserved'],['a']); self.assertEqual(p['extra_preserved'],['extra']); self.assertEqual(p['missing_unselected'],[])
    def test_partial_plan(self): self.assertEqual(review(self.bundle,self.digest,self.damaged,[])['missing_unselected'],['b'])
    def test_no_replace(self):
        with self.assertRaises(BootstrapError): review(self.bundle,self.digest,self.damaged,['a'])
    def test_tampered_archive(self):
        (self.bundle/'source.zip').write_bytes(b'bad')
        with self.assertRaises(BootstrapError): inspect_bundle(self.bundle,self.digest)
    def test_wrong_bootstrap_digest(self):
        with self.assertRaises(BootstrapError): inspect_bundle(self.bundle,'0'*64)
    def test_incomplete(self):
        (self.bundle/'INCOMPLETE').touch()
        with self.assertRaises(BootstrapError): self.plan()
    def test_stale_review(self):
        p=self.plan()
        with zipfile.ZipFile(self.damaged,'a') as z: z.writestr('new','x')
        with self.assertRaises(BootstrapError): restore(self.bundle,self.digest,self.damaged,p,digest_plan(p),sys.executable,self.dest)
        self.assertFalse(self.dest.exists())
    def test_approval_mismatch(self):
        with self.assertRaises(BootstrapError): restore(self.bundle,self.digest,self.damaged,self.plan(),'0'*64,sys.executable,self.dest)
        self.assertFalse(self.dest.exists())
    def test_partial_restore_marker(self):
        p=self.plan()
        with patch('project_bootstrap.rebuild',side_effect=BootstrapError('simulated env failure')):
            with self.assertRaises(BootstrapError): restore(self.bundle,self.digest,self.damaged,p,digest_plan(p),sys.executable,self.dest)
        self.assertTrue((self.dest/'INCOMPLETE').exists()); self.assertEqual((self.dest/'project/b').read_text(),'missing'); self.assertFalse((self.dest/'receipt.json').exists())
    def test_copy_restore(self):
        p=self.plan()
        with patch('project_bootstrap.rebuild',return_value={'test':'mocked environment'}):
            r=restore(self.bundle,self.digest,self.damaged,p,digest_plan(p),sys.executable,self.dest)
            with self.assertRaises(FileExistsError): restore(self.bundle,self.digest,self.damaged,p,digest_plan(p),sys.executable,self.dest)
        self.assertFalse(r['project_functionality_verified']); self.assertFalse((self.dest/'INCOMPLETE').exists()); self.assertEqual((self.dest/'project/a').read_text(),'changed'); self.assertEqual((self.dest/'project/extra').read_text(),'keep'); self.assertEqual((self.src/'a').read_text(),'original')
    def test_nested_destination(self):
        with self.assertRaises(BootstrapError): create(self.src,sys.executable,self.lock,self.wheels,self.src/'nested')
