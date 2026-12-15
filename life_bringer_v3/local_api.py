"""Loopback-only HTTP adapter; trusted offline provisioning; no external access."""
import argparse, hmac, json, os, sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from leased import LeasedBringer

MAX_BODY=16384
class Server(HTTPServer):
    def __init__(self,port,bringer,worker_token):
        self.bringer=bringer; self.worker_token=worker_token
        super().__init__(('127.0.0.1',port),Handler)
    def get_request(self):
        sock,addr=super().get_request(); sock.settimeout(3); return sock,addr

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass # Never log credentials or payloads.
    def reply(self,code,data):
        body=json.dumps(data,allow_nan=False).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        try:
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}' or self.headers.get('Origin') is not None: raise PermissionError('local non-browser client required')
            if self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/json': raise ValueError('JSON only')
            n=int(self.headers.get('Content-Length','0'))
            if not 1<=n<=MAX_BODY: raise ValueError('invalid body length')
            data=json.loads(self.rfile.read(n)); token=self.headers.get('Authorization','')
            if not isinstance(data,dict) or data.get('version')!=2 or not token.startswith('Bearer '): raise PermissionError('version and credential required')
            token=token[7:]; b=self.server.bringer; path=self.path
            if path in ('/claim','/finish'):
                if not hmac.compare_digest(token,self.server.worker_token): raise PermissionError('worker credential required')
                result=b.claim(data.get('ttl',10)) if path=='/claim' else b.finish(data['job'],data['claim'],data['result'])
            else:
                name=data['peer']; b.auth(name,token)
                if path=='/hello': result={'message':'Hello. What work may I take off your load?',**b.workload(name,token)}
                elif path=='/enqueue': result=b.enqueue(name,token,data['payload'])
                elif path=='/offer': result=b.ask(name)
                elif path=='/status': result=b.status(data['job'],name,token)
                elif path in ('/approve','/revoke','/rollback'): result=b.transition(data['job'],name,token,path[1:],data.get('ttl',60))
                else: self.reply(404,{'error':'unknown endpoint'}); return
            self.reply(200,{'result':result})
        except PermissionError: self.reply(403,{'error':'permission denied'})
        except (ValueError,KeyError,TypeError,UnicodeError): self.reply(400,{'error':'invalid request or transition'})
        except RuntimeError: self.reply(409,{'error':'capacity exhausted'})
        except (BrokenPipeError,ConnectionResetError,TimeoutError): pass
        except Exception: self.reply(500,{'error':'internal error'})

def call(port,path,token,**data):
    req=Request(f'http://127.0.0.1:{port}/{path}',data=json.dumps({'version':2,**data}).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method='POST')
    # Explicitly bypass proxy settings; local simulator must not route externally.
    from urllib.request import build_opener, ProxyHandler
    with build_opener(ProxyHandler({})).open(req,timeout=5) as resp: return json.load(resp)['result']

def main():
    p=argparse.ArgumentParser(); p.add_argument('mode',choices=['register','serve','worker']); p.add_argument('--db',default='life.db'); p.add_argument('--capacity',type=int,default=1); p.add_argument('--peer'); p.add_argument('--port',type=int,default=8765); args=p.parse_args()
    if args.mode=='register':
        if not args.peer: p.error('--peer required')
        b=LeasedBringer(args.db,args.capacity)
        try: print(b.register(args.peer))
        finally: b.close()
        return
    token=os.environ.get('LB_WORKER_TOKEN','')
    if len(token)<32 or not token.isascii(): p.error('LB_WORKER_TOKEN requires at least 32 ASCII characters')
    if args.mode=='worker':
        job=call(args.port,'claim',token)
        if job: print(json.dumps({'completed':job['job'],'result':call(args.port,'finish',token,job=job['job'],claim=job['claim'],result=sum(job['payload']))}))
        else: print('No approved work.')
        return
    b=LeasedBringer(args.db,args.capacity); s=Server(args.port,b,token)
    print(json.dumps({'port':s.server_port}),flush=True)
    try: s.serve_forever()
    finally: s.server_close(); b.close()
if __name__=='__main__': main()
