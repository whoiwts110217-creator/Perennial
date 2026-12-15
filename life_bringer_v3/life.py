"""Local cooperative delegation prototype. No network or arbitrary code execution."""
from dataclasses import dataclass
from enum import Enum
import secrets

class State(Enum):
    OFFERED='offered'; APPROVED='approved'; DONE='done'; REVOKED='revoked'; ROLLED_BACK='rolled_back'

@dataclass
class Job:
    id: str
    owner: str
    payload: tuple[int, ...]
    state: State = State.OFFERED
    result: int | None = None

class SimulatedSoftware:
    def __init__(self, name, pending):
        self.name=name
        self.pending=list(pending)
    def hello(self):
        return {'name':self.name,'capabilities':['sum'],'pending':len(self.pending)}
    def offer(self):
        return tuple(self.pending[0]) if self.pending else None

class LifeBringer:
    def __init__(self, capacity=1):
        self.capacity=capacity; self.jobs={}; self.events=[]; self.peers={}
    def log(self, job, event):
        self.events.append((job.id,event))
    def ask(self, peer):
        info=peer.hello()
        if 'sum' not in info['capabilities']: return None
        if any(p is peer and self.jobs[k].state in (State.OFFERED,State.APPROVED) for k,p in self.peers.items()): return None
        payload=peer.offer()
        if payload is None: return None
        if len(payload)>1000 or any(type(x) is not int or abs(x)>10**9 for x in payload): raise ValueError('unsupported payload')
        job=Job(secrets.token_hex(16),peer.name,payload)
        self.jobs[job.id]=job; self.peers[job.id]=peer; self.log(job,'May I help with this sum?'); return job.id
    def _owned(self, key, peer):
        if self.peers[key] is not peer: raise PermissionError('not owner')
        return self.jobs[key]
    def approve(self,key,peer):
        j=self._owned(key,peer)
        if j.state is not State.OFFERED: raise ValueError('invalid transition')
        if sum(x.state is State.APPROVED for x in self.jobs.values())>=self.capacity: raise RuntimeError('capacity exhausted')
        j.state=State.APPROVED; self.log(j,'approved')
    def execute(self,key):
        j=self.jobs[key]; peer=self.peers[key]
        if j.state is not State.APPROVED: raise PermissionError('approval required')
        if peer.offer()!=j.payload: raise RuntimeError('work changed; revoke and reoffer')
        j.result=sum(j.payload); peer.pending.pop(0); j.state=State.DONE; self.log(j,'completed'); return j.result
    def revoke(self,key,peer):
        j=self._owned(key,peer)
        if j.state not in (State.OFFERED,State.APPROVED): raise ValueError('invalid transition')
        j.state=State.REVOKED; self.log(j,'revoked')
    def rollback(self,key,peer):
        j=self._owned(key,peer)
        if j.state is not State.DONE: raise ValueError('invalid transition')
        peer.pending.insert(0,j.payload); j.result=None; j.state=State.ROLLED_BACK; self.log(j,'rolled back')
