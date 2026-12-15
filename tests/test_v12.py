import tempfile, unittest, zipfile, json
from pathlib import Path
from continuity_package import prepare, build, verify, encoded
from bootstrap import sha, BootstrapError

class ContinuityPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.p=Path(self.temp.name)
        self.base=self.make('base.zip',{'new/main.py':b'current','new/README.md':b'new notes'})
        self.old=self.make('old.zip',{'old/main.py':b'old','old/missing.py':b'original','old/README.md':b'old notes'})
        self.other=self.make('other.zip',{'other/missing.py':b'alternative','other/asset.bin':b'\x00\x01'})
    def make(self,name,files):
        p=self.p/name
        with zipfile.ZipFile(p,'w') as z:
            for k,v in files.items(): z.writestr(k,v)
        return (p,sha(p.read_bytes()))
    def plan(self,sel=None,donors=None): return prepare(self.base,donors if donors is not None else [self.old,self.other],sel or {},True)[0]
    def pack(self,sel=None):
        sel=sel or {}; plan=self.plan(sel); output=self.p/'result.zip'; digest=sha(encoded(plan)); result=build(self.base,[self.old,self.other],sel,digest,output,True); return output,digest,result
    def test_no_implicit_recovery(self):
        p=self.plan(); self.assertEqual(len(p['files']),2); self.assertEqual(p['unselected_missing_paths'],['asset.bin','missing.py'])
    def test_conflicting_donors(self): self.assertEqual(len(self.plan()['candidates']['missing.py']),2)
    def test_selection_preserves_current(self):
        p,d,_=self.pack({'missing.py':0}); verify(p,d)
        with zipfile.ZipFile(p) as z:
            self.assertEqual(z.read('project/main.py'),b'current'); self.assertEqual(z.read('project/missing.py'),b'original'); self.assertNotIn('project/asset.bin',z.namelist())
    def test_alternative_selection(self):
        p,_,_=self.pack({'missing.py':1,'asset.bin':1})
        with zipfile.ZipFile(p) as z: self.assertEqual(z.read('project/missing.py'),b'alternative'); self.assertEqual(z.read('project/asset.bin'),b'\x00\x01')
    def test_no_overwrite(self):
        with self.assertRaises(BootstrapError): self.plan({'main.py':0})
    def test_invalid_index(self):
        for index in [-1,2,True,'0']:
            with self.subTest(index=index),self.assertRaises(BootstrapError): self.plan({'missing.py':index})
    def test_missing_selection(self):
        with self.assertRaises(BootstrapError): self.plan({'notpresent':0})
    def test_wrong_approval(self):
        with self.assertRaises(BootstrapError): build(self.base,[self.old],{'missing.py':0},'bad',self.p/'result.zip',True)
        self.assertFalse((self.p/'result.zip').exists())
    def test_modified_donor(self):
        p,d=self.old; p.write_bytes(b'modified')
        with self.assertRaises(BootstrapError): self.plan()
    def test_untrusted_digest(self):
        with self.assertRaises(BootstrapError): prepare((self.base[0],None),[],{},True)
    def test_case_collision(self):
        x=self.make('case.zip',{'root/MAIN.PY':b'x'})
        with self.assertRaises(BootstrapError): self.plan({'MAIN.PY':0},[x])
    def test_prefix_collision(self):
        x=self.make('prefix.zip',{'root/main.py/sub':b'x'})
        with self.assertRaises(BootstrapError): self.plan({'main.py/sub':0},[x])
    def test_duplicate_archive(self):
        with self.assertRaises(BootstrapError): self.plan(donors=[self.old,self.old])
    def test_no_output_overwrite(self):
        p,d,_=self.pack(); before=p.read_bytes()
        with self.assertRaises(FileExistsError): build(self.base,[self.old,self.other],{},d,p,True)
        self.assertEqual(p.read_bytes(),before)
    def test_package_tampering(self):
        p,d,_=self.pack(); q=self.p/'tamper.zip'
        with zipfile.ZipFile(p) as src,zipfile.ZipFile(q,'w') as out:
            for name in src.namelist(): out.writestr(name,b'tampered' if name=='project/main.py' else src.read(name))
        with self.assertRaises(BootstrapError): verify(q,d)
    def test_manifest_trust(self):
        p,d,_=self.pack()
        with self.assertRaises(BootstrapError): verify(p,'0'*64)
    def test_unsafe_archive(self):
        x=self.make('unsafe.zip',{'../bad':b'x'})
        with self.assertRaises(BootstrapError): self.plan(donors=[x])
    def test_source_instructions_not_authority(self):
        p,d,_=self.pack(); self.assertFalse(verify(p,d)['execution_authorized'])

if __name__=='__main__': unittest.main()
