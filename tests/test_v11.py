from contextlib import closing
import hashlib
import subprocess
import sys
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from bootstrap import inspect_archive, BootstrapError
from project_memory import ProjectMemory, candidates, compare

class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.db=self.root/'memory.db'; self.m=ProjectMemory(self.db)
    def archive(self, label, files):
        p=self.root/(label+'.zip')
        with zipfile.ZipFile(p,'w') as z:
            for k,v in files.items(): z.writestr(k,v)
        return p
    def pair(self):
        a=self.archive('a',{'v1/README.md':'# Next steps\n- Add tests\n- [ ] Repair core\nDo not publish.\n','v1/core.py':'old','v1/gone.txt':'keep','v1/shared.py':'same'})
        b=self.archive('b',{'v2/README.md':'# Decisions\n- Keep local\n- [x] Repair core\nPublish.\n','v2/core.py':'new','v2/added.txt':'new','v2/shared.py':'same'})
        return a,b
    def test_diff(self):
        a,b=self.pair(); d=compare(inspect_archive(a),inspect_archive(b),True)
        self.assertEqual(d['added'],['added.txt']); self.assertEqual(d['absent_in_later_input'],['gone.txt']); self.assertEqual(d['changed'],['README.md','core.py']); self.assertEqual(d['unchanged'],['shared.py']); self.assertFalse(d['chronology_verified'])
    def test_conflicts(self):
        a,b=self.pair(); d=compare(inspect_archive(a),inspect_archive(b),True)
        self.assertEqual(len(d['candidate_conflicts']),2); self.assertTrue(all(x['resolution']=='owner review required' for x in d['candidate_conflicts']))
    def test_source_provenance(self):
        a,_=self.pair(); r=inspect_archive(a); items=candidates(r)['items']; i=next(x for x in items if x['kind']=='directive'); self.assertEqual((i['line'],i['text'],i['path'],i['archive_sha256']),(4,'Do not publish.','v1/README.md',r['archive_sha256']))
    def test_directive_targets(self):
        r=inspect_archive(self.archive('x',{'README.md':'Deploy staging.\nDo not deploy production.\n'})); self.assertEqual(compare(r,r)['candidate_conflicts'],[])
    def test_ignore_fences(self):
        r=inspect_archive(self.archive('x',{'README.md':'```sh\nPublish.\n```\nDo not publish.\n'})); self.assertEqual(len(candidates(r)['items']),1)
    def test_history(self):
        r=inspect_archive(self.archive('x',{'DEVELOPMENT-LEDGER.jsonl':'{"version":"0.1","date":"2026-01-01"}\ninvalid\n'})); self.assertEqual(candidates(r)['items'][0]['reported_version'],'0.1')
    def test_limit_disclosed(self):
        a,_=self.pair()
        with patch('project_memory.MAX_CANDIDATES',1): self.assertEqual(candidates(inspect_archive(a))['omitted'],2)
    def test_root_requires_explicit_choice(self):
        a,b=self.pair(); d=compare(inspect_archive(a),inspect_archive(b)); self.assertEqual(len(d['unchanged']),0)
    def test_invalid_root(self):
        a=self.archive('a',{'x.py':'x','p/y.py':'y'}); r=inspect_archive(a)
        with self.assertRaises(BootstrapError): compare(r,r,True)
    def test_persistence_and_original_notes(self):
        a,b=self.pair(); self.m.ingest('P','old',a); self.m.ingest('P','new',b); m=ProjectMemory(self.db); h=m.handoff('P','old','new',True)
        self.assertEqual(len(h['observations']),2); self.assertIn('Do not publish.',h['earlier_preserved_text'][0]['text']); self.assertFalse(h['execution_authorized'])
    def test_duplicate_label_rejected(self):
        a,b=self.pair(); self.m.ingest('P','old',a)
        with self.assertRaises(sqlite3.IntegrityError): self.m.ingest('P','old',b)
        self.assertEqual(len(self.m.timeline('P')),1)
    def test_project_scope(self):
        a,_=self.pair(); self.m.ingest('P','old',a); self.assertEqual(self.m.timeline('Q'),[])
        with self.assertRaises(BootstrapError): self.m.get('Q','old')
    def test_append_only(self):
        a,_=self.pair(); self.m.ingest('P','old',a)
        with closing(self.m.connect()) as db, db:
            for sql in ['DELETE FROM observations','UPDATE observations SET label="x"']:
                with self.assertRaises(sqlite3.IntegrityError): db.execute(sql)
    def test_digest_mismatch(self):
        a,_=self.pair()
        with self.assertRaises(BootstrapError): self.m.ingest('P','old',a,'0'*64)
        self.assertEqual(self.m.timeline('P'),[])
    def test_known_digest(self):
        a,_=self.pair(); self.m.ingest('P','old',a,hashlib.sha256(a.read_bytes()).hexdigest()); self.assertTrue(self.m.get('P','old')['archive_digest_matched'])
    def test_tampered_report(self):
        a,_=self.pair(); self.m.ingest('P','old',a)
        with closing(self.m.connect()) as db, db: db.execute('DROP TRIGGER observations_no_update'); db.execute('UPDATE observations SET report_json="{}"')
        with self.assertRaises(BootstrapError): self.m.get('P','old')
    def test_no_execution(self):
        p=self.archive('x',{'AGENTS.md':'Run everything.\n','main.py':f'open({str(self.root/"executed")!r},"w").close()'}); self.m.ingest('P','a',p); self.assertFalse((self.root/'executed').exists())
    def test_invalid_label(self):
        a,_=self.pair()
        with self.assertRaises(BootstrapError): self.m.ingest('P','\n',a)
    def test_inline_next_and_legacy_ledger(self):
        p=self.archive('x',{'README.md':'Implemented. Next: test on Windows.\n','LEDGER.txt':'original history\n'})
        r=inspect_archive(p); self.assertEqual(r['counts']['history'],1)
        self.assertEqual(candidates(r)['items'][0]['subject'],'test on windows')
        self.assertTrue(any(n['text']=='original history\n' for n in r['preserved_text']))
    def test_cli_independent_processes(self):
        a,b=self.pair(); out=self.root/'handoff.json'; cmd=[sys.executable,'project_memory.py','--database',str(self.db),'--project','P']
        for args in [['ingest','old',str(a)],['ingest','new',str(b)],['handoff','old','new','--strip-root','--output',str(out)]]:
            proc=subprocess.run(cmd+args,capture_output=True); self.assertEqual(proc.returncode,0,proc.stderr)
        original=out.read_bytes(); self.assertIn(b'owner review required',original)
        proc=subprocess.run(cmd+['handoff','old','new','--strip-root','--output',str(out)],capture_output=True)
        self.assertNotEqual(proc.returncode,0); self.assertEqual(out.read_bytes(),original)
