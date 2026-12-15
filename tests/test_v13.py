import tempfile, unittest, zipfile, stat
from pathlib import Path
from bootstrap import sha, BootstrapError
from continuity_package import prepare, build, encoded
from recovery_stage import stage, check_stage
class StageTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.p=Path(t.name)
        self.base=self.p/'base.zip'
        with zipfile.ZipFile(self.base,'w') as z:
            z.writestr('main.py',b'raise RuntimeError("must not execute")'); z.writestr('nested/data.bin',b'\x00\xff')
        self.spec=(self.base,sha(self.base.read_bytes())); self.plan=prepare(self.spec,[],{})[0]; self.digest=sha(encoded(self.plan)); self.package=self.p/'package.zip'
        self.result=build(self.spec,[],{},self.digest,self.package); self.dest=self.p/'stage'
    def run_stage(self,**kw):
        return stage(kw.get('package',self.package),kw.get('plan',self.digest),kw.get('digest',self.result['package_sha256']),kw.get('dest',self.dest))
    def test_stage(self):
        r=self.run_stage(); self.assertTrue(r['matches']); self.assertFalse(r['executed']); self.assertFalse(r['installed_dependencies']); self.assertEqual((self.dest/'nested/data.bin').read_bytes(),b'\x00\xff')
    def test_wrong_package(self):
        with self.assertRaises(BootstrapError): self.run_stage(digest='0'*64)
        self.assertFalse(self.dest.exists())
    def test_wrong_plan(self):
        with self.assertRaises(BootstrapError): self.run_stage(plan='0'*64)
        self.assertFalse(self.dest.exists())
    def test_existing(self):
        self.dest.mkdir(); f=self.dest/'keep'; f.write_text('untouched')
        with self.assertRaises(FileExistsError): self.run_stage()
        self.assertEqual(f.read_text(),'untouched')
    def test_no_overwrite(self):
        self.run_stage()
        with self.assertRaises(FileExistsError): self.run_stage()
    def test_changed_stage(self):
        self.run_stage(); (self.dest/'main.py').write_text('different'); self.assertEqual(check_stage(self.dest,self.plan)['unexpected_or_changed'],['main.py'])
    def test_missing_stage(self):
        self.run_stage(); (self.dest/'main.py').unlink(); self.assertEqual(check_stage(self.dest,self.plan)['missing'],['main.py'])
    def test_added_file(self):
        self.run_stage(); (self.dest/'new').touch(); self.assertFalse(check_stage(self.dest,self.plan)['matches'])
    def test_symlink(self):
        self.run_stage(); (self.dest/'main.py').unlink(); (self.dest/'main.py').symlink_to(self.base); self.assertFalse(check_stage(self.dest,self.plan)['matches'])
    def test_link_archive(self):
        q=self.p/'bad.zip'
        with zipfile.ZipFile(self.package) as old,zipfile.ZipFile(q,'w') as out:
            for name in old.namelist():
                if name=='project/main.py':
                    i=zipfile.ZipInfo(name); i.create_system=3; i.external_attr=(stat.S_IFLNK|0o777)<<16; out.writestr(i,old.read(name))
                else: out.writestr(name,old.read(name))
        with self.assertRaises(BootstrapError): self.run_stage(package=q,digest=sha(q.read_bytes()))
        self.assertFalse(self.dest.exists())
    def test_cleanup_failure(self):
        from unittest.mock import patch
        with patch('recovery_stage.check_stage',return_value={'matches':False}),self.assertRaises(BootstrapError): self.run_stage()
        self.assertFalse(self.dest.exists())
    def test_invalid_digest(self):
        with self.assertRaises(BootstrapError): self.run_stage(digest=None)
if __name__=='__main__': unittest.main()
