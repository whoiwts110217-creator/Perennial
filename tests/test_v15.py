import tempfile, unittest, os, zipfile
from pathlib import Path
from unittest.mock import patch
from folder_checkpoint import capture, safe_path
from bootstrap import BootstrapError, inspect_archive
from project_memory import compare
from continuity_package import prepare, build, encoded
from recovery_stage import stage, check_stage
from bootstrap import sha

class FolderCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.src=self.root/'source'; self.src.mkdir()
        (self.src/'a.py').write_bytes(b'print(1)\n'); (self.src/'README.md').write_text('test')
    def test_roundtrip(self):
        a=self.root/'a.zip'; b=self.root/'b.zip'; bundle=self.root/'recovery.zip'
        original=capture(self.src,a); (self.src/'a.py').unlink(); (self.src/'README.md').write_text('changed'); (self.src/'extra').write_bytes(b'')
        damaged=capture(self.src,b); comparison=compare(original['bootstrap'],damaged['bootstrap'])
        self.assertEqual(comparison['absent_in_later_input'],['a.py'])
        args=((b,damaged['archive_sha256']),[(a,original['archive_sha256'])],{'a.py':0})
        plan,_=prepare(*args); digest=sha(encoded(plan)); evidence=build(*args,digest,bundle)
        dst=self.root/'restored'; stage(bundle,digest,evidence['package_sha256'],dst)
        self.assertTrue(check_stage(dst,plan)['matches']); self.assertEqual((dst/'a.py').read_bytes(),b'print(1)\n'); self.assertEqual((dst/'README.md').read_text(),'changed'); self.assertTrue((dst/'extra').exists())
    def test_existing_output(self):
        p=self.root/'exists.zip'; p.write_bytes(b'keep')
        with self.assertRaises(BootstrapError): capture(self.src,p)
        self.assertEqual(p.read_bytes(),b'keep')
    def test_output_inside(self):
        with self.assertRaises(BootstrapError): capture(self.src,self.src/'inside.zip')
    def test_links(self):
        (self.src/'link').symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(BootstrapError): capture(self.src,self.root/'a.zip')
    def test_hardlinks(self):
        os.link(self.src/'a.py', self.src/'hard')
        with self.assertRaises(BootstrapError): capture(self.src,self.root/'a.zip')
    def test_aliases(self):
        (self.src/'README.MD').write_text('different')
        if len(list(self.src.iterdir()))==2: self.skipTest('case insensitive filesystem')
        with self.assertRaises(BootstrapError): capture(self.src,self.root/'a.zip')
    def test_portable_names(self):
        for name in ['a/COM¹.txt','CONIN$','AUX .txt','bad?.py','a/../b','x.']:
            with self.subTest(name=name), self.assertRaises(BootstrapError): safe_path(name)
    def test_source_change(self):
        from folder_checkpoint import read_entry
        def change(root,rel,expected):
            data=read_entry(root,rel,expected)
            if rel=='a.py': (root/rel).write_bytes(b'changed')
            return data
        with patch('folder_checkpoint.read_entry',side_effect=change), self.assertRaises(BootstrapError): capture(self.src,self.root/'a.zip')
        self.assertFalse((self.root/'a.zip').exists())
    def test_empty_directory_recorded(self):
        (self.src/'empty').mkdir(); p=self.root/'a.zip'; result=capture(self.src,p)
        self.assertIn('empty',result['directories']); self.assertIn('empty/',zipfile.ZipFile(p).namelist())
    def test_limits(self):
        with patch('folder_checkpoint.MAX_FILE',1), self.assertRaises(BootstrapError): capture(self.src,self.root/'a.zip')
        self.assertFalse((self.root/'a.zip').exists())
if __name__=='__main__': unittest.main()
