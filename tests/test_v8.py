import copy, json, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph
from ecosystem import export_health
from durable_receiver import Receiver
from health_agent import run_agent

ROOT=Path(__file__).resolve().parents[1]
class V8(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root=Path(t.name)
        self.token='owner-test-123456789'; self.key=b'k'*32; self.now=1000
        self.p=Perennial(self.root/'app.db',self.token); self.addCleanup(self.p.close)
        self.p.register(self.token,'core',{'private':'never transmit'}); save_graph(self.p,self.token,{'core':[]})
        self.path=self.root/'inbox.db'; self.r=self.open(create=True); self.addCleanup(self.r.close)
    def open(self,**kw): return Receiver(self.path,self.key,clock=lambda:self.now,**kw)
    def send(self): return export_health(self.p,self.token,self.key,confirm=True,clock=lambda:self.now)
    def test_restart_replay(self):
        e=self.send(); self.r.accept(e); other=self.open(); self.addCleanup(other.close)
        with self.assertRaises(PermissionError): other.accept(e)
        self.assertEqual(other.status()['accepted'],1)
    def test_missing_inbox_fails(self):
        path=self.root/'missing.db'
        with self.assertRaises(Exception): Receiver(path,self.key)
        self.assertFalse(path.exists())
    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError): self.open(create=True)
    def test_key_binding(self):
        with self.assertRaises(PermissionError): Receiver(self.path,b'x'*32)
    def test_tamper_no_mutation(self):
        e=self.send(); e['body']['report']['total']=2
        with self.assertRaises(PermissionError): self.r.accept(e)
        self.assertEqual(self.r.status()['accepted'],0)
    def test_expiry_boundary(self):
        e=self.send(); self.now+=60; self.r.accept(e)
        self.now+=1
        with self.assertRaises(PermissionError): self.r.accept(e)
    def test_rollback_after_prune(self):
        e=self.send(); self.r.accept(e); self.now+=61; self.r.accept(self.send()); self.now-=61
        with self.assertRaises(PermissionError): self.r.accept(e)
    def test_out_of_order(self):
        e=self.send(); self.now+=1; self.r.accept(self.send())
        with self.assertRaises(PermissionError): self.r.accept(e)
    def test_concurrent_duplicate(self):
        e=self.send(); barrier=threading.Barrier(2); results=[]
        def worker():
            r=self.open()
            try:
                barrier.wait(timeout=5)
                try: r.accept(e); results.append('accepted')
                except PermissionError: results.append('rejected')
            finally: r.close()
        threads=[threading.Thread(target=worker) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join(10)
        self.assertEqual(sorted(results),['accepted','rejected']); self.assertEqual(self.r.status()['accepted'],1)
    def test_latest_private_free(self):
        self.r.accept(self.send()); self.assertNotIn('private',json.dumps(self.r.status())); self.assertNotIn('core',json.dumps(self.r.status()))
    def test_process_restart(self):
        env={**os.environ,'PERENNIAL_HEALTH_KEY':self.key.hex()}; self.now=int(time.time()); data=json.dumps(self.send())
        cmd=[sys.executable,str(ROOT/'durable_receiver.py'),'receive','--db',str(self.path)]
        first=subprocess.run(cmd,input=data,text=True,capture_output=True,env=env,timeout=10)
        second=subprocess.run(cmd,input=data,text=True,capture_output=True,env=env,timeout=10)
        self.assertEqual(first.returncode,0,first.stderr); self.assertEqual(second.returncode,1); self.assertIn('duplicate',second.stderr)
    def agent(self,stop,emit,**kw):
        return run_agent(self.p,self.token,self.key,stop,emit,**{'confirm':True,'interval':.05,'max_samples':3,'clock':lambda:self.now,**kw})
    def test_agent_requires_consent(self):
        with self.assertRaises(PermissionError): self.agent(threading.Event(),lambda e:None,confirm=False)
    def test_agent_change_only(self):
        messages=[]; before=self.p.db.total_changes; result=self.agent(threading.Event(),messages.append)
        self.assertEqual(result['sent'],1); self.assertEqual(result['samples'],3); self.assertEqual(before,self.p.db.total_changes)
    def test_agent_change(self):
        messages=[]
        def emit(e):
            messages.append(e)
            if len(messages)==1: self.p.set_mode(self.token,'core','stopped')
        self.agent(threading.Event(),emit); self.assertEqual(len(messages),2); self.assertEqual(messages[-1]['body']['report']['stopped'],1)
    def test_agent_heartbeat(self):
        messages=[]; ticks=iter([0,31,62]); self.agent(threading.Event(),messages.append,monotonic=lambda:next(ticks)); self.assertEqual(len(messages),3)
    def test_agent_stop(self):
        stop=threading.Event(); messages=[]
        def emit(e): messages.append(e); stop.set()
        result=self.agent(stop,emit); self.assertEqual(result['samples'],1); self.assertTrue(result['stopped'])
    def test_agent_pre_stopped(self):
        stop=threading.Event(); stop.set(); self.assertEqual(self.agent(stop,lambda e:self.fail())['samples'],0)
    def test_agent_process(self):
        env={**os.environ,'PERENNIAL_HEALTH_KEY':self.key.hex(),'PERENNIAL_OWNER_TOKEN':self.token}
        cmd=[sys.executable,str(ROOT/'health_agent.py'),'--db',str(self.root/'app.db'),'--samples','1']
        denied=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=10); self.assertNotEqual(denied.returncode,0)
        allowed=subprocess.run(cmd+['--confirm-share'],env=env,capture_output=True,text=True,timeout=10)
        self.assertEqual(allowed.returncode,0,allowed.stderr); self.now=int(time.time()); self.r.accept(json.loads(allowed.stdout)); self.assertEqual(self.r.status()['accepted'],1)
