import copy, json, tempfile, unittest
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph
from validated_repair import review_repair, apply_repair
from record_validator import parse_record, validate, transform
from ecosystem import report, export_health, receive_health

V='record-transform-v1'
def source(ops): return {'kind':'source-text','source':json.dumps({'format':V,'operations':ops})}
OPS=[{'op':'trim','field':'name'},{'op':'rename','from':'name','to':'label'},{'op':'default','field':'count','value':0},{'op':'select','fields':['label','count']}]
CASES=[[{'name':'  one ','other':True},{'label':'one','count':0}],[{'name':'two','count':7},{'label':'two','count':7}]]

class V7(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.token='owner-test-123456789'; self.p=Perennial(Path(t.name)/'db',self.token); self.addCleanup(self.p.close)
        self.p.register(self.token,'core',source(OPS)); self.snap=self.p.checkpoint(self.token,'core')
        self.bad=source([{'op':'default','field':'bad','value':True}]); self.p.write(self.token,'core',self.bad)
        self.p.set_mode(self.token,'core','dormant'); self.p.register(self.token,'ui',{'private':'never share this'})
        save_graph(self.p,self.token,{'core':[],'ui':['core']})
        self.key=b'k'*32; self.clock=lambda:1000; self.seen={}
    def review(self,cases=CASES): return review_repair(self.p,self.token,'core',self.snap,cases,validator=V)
    def apply(self,r,**kw): return apply_repair(self.p,self.token,'core',self.snap,CASES,approved_review=r,**{'confirm':True,'validator':V,**kw})
    def send(self,**kw): return export_health(self.p,self.token,self.key,**{'confirm':True,'clock':self.clock,**kw})
    def recv(self,e,**kw): return receive_health(e,self.key,self.seen,**{'clock':self.clock,**kw})
    def test_record_repair(self):
        r=self.apply(self.review()); self.assertEqual(self.p.read(self.token,'core'),source(OPS)); self.assertEqual(r['mode'],'dormant'); self.assertFalse(r['resumed']); self.assertIsNotNone(r['rollback_checkpoint'])
    def test_wrong_expected(self):
        c=copy.deepcopy(CASES); c[0][1]['count']=False
        with self.assertRaises(ValueError): self.review(c)
    def test_duplicate_input(self):
        with self.assertRaises(ValueError): self.review([CASES[0],CASES[0]])
    def test_approval_type_binding(self):
        r=self.review(); r['cases'][0][1]['count']=False
        with self.assertRaises(PermissionError): self.apply(r)
    def test_wrong_validator(self):
        r=self.review()
        with self.assertRaises(ValueError): self.apply(r,validator='restricted-arithmetic-v1')
    def test_stale_review(self):
        r=self.review(); self.p.set_mode(self.token,'core','active'); self.p.set_mode(self.token,'core','dormant')
        with self.assertRaises(PermissionError): self.apply(r)
    def test_unknown_op(self):
        with self.assertRaises(ValueError): parse_record(source([{'op':'exec','code':'print(1)'}])['source'].encode())
    def test_duplicate_json_keys(self):
        with self.assertRaises(ValueError): parse_record(b'{"format":"record-transform-v1","format":"record-transform-v1","operations":[]}')
    def test_rename_conflict(self):
        with self.assertRaises(ValueError): transform(parse_record(source(OPS)['source'].encode()),{'name':'x','label':'y'})
    def test_nested_payload(self):
        with self.assertRaises(ValueError): transform(parse_record(source(OPS)['source'].encode()),{'name':{'nested':'x'}})
    def test_oversize(self):
        with self.assertRaises(ValueError): parse_record(b' '*4097)
    def test_report_counts(self):
        r=report(self.p,self.token); self.assertEqual((r['total'],r['healthy'],r['available'],r['blocked'],r['dormant']),(2,2,0,1,1)); self.assertFalse(r['automatic_repair'])
    def test_report_corruption(self):
        self.p.db.execute('UPDATE apps SET state=? WHERE id=?',(b'broken','core'))
        self.assertEqual(report(self.p,self.token)['healthy'],1)
    def test_report_privacy(self):
        e=self.send(); s=json.dumps(e); self.assertNotIn('never share',s); self.assertNotIn('core',s); self.assertNotIn(self.token,s); self.assertEqual(self.recv(e)['total'],2)
    def test_requires_consent(self):
        with self.assertRaises(PermissionError): self.send(confirm=False)
    def test_wrong_owner(self):
        with self.assertRaises(PermissionError): export_health(self.p,'unauthorized',self.key,confirm=True)
    def test_wrong_key(self):
        with self.assertRaises(PermissionError): receive_health(self.send(),b'x'*32,{},clock=self.clock)
    def test_tamper(self):
        e=self.send(); e['body']['report']['automatic_repair']=True
        with self.assertRaises(PermissionError): self.recv(e)
    def test_expired(self):
        with self.assertRaises(PermissionError): self.recv(self.send(),clock=lambda:1061)
    def test_replay(self):
        e=self.send(); self.recv(e)
        with self.assertRaises(PermissionError): self.recv(e)
    def test_no_state_mutation(self):
        before=self.p.db.total_changes; self.recv(self.send()); self.assertEqual(self.p.db.total_changes,before)
    def test_stopped_count(self):
        self.p.set_mode(self.token,'core','stopped'); self.assertEqual(self.recv(self.send())['stopped'],1)
