"""Opt-in Life Bringer v0.3 service extension: read-only health flag review.
Uses the original local API for all original endpoints. No repair authority.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'life_bringer_v3'))
from local_api import Server, Handler, MAX_BODY
from leased import LeasedBringer


class DiagnosticHandler(Handler):
    def do_POST(self):
        if self.path != '/diagnostic-review':
            return super().do_POST()
        try:
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}' or self.headers.get('Origin') is not None:
                raise PermissionError('local non-browser client required')
            if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json':
                raise ValueError('JSON only')
            n = int(self.headers.get('Content-Length', '0'))
            if not 1 <= n <= MAX_BODY:
                raise ValueError('invalid body length')
            data = json.loads(self.rfile.read(n))
            auth = self.headers.get('Authorization', '')
            if not auth.startswith('Bearer '):
                raise PermissionError('credential required')
            if not isinstance(data, dict) or set(data) != {'version','peer','flags','operation'} or data['version'] != 2 or data['operation'] != 'diagnostic_review':
                raise ValueError('unsupported request')
            self.server.bringer.auth(data['peer'], auth[7:])
            flags = data['flags']
            if not isinstance(flags, list) or not 1 <= len(flags) <= 100 or any(type(v) is not bool for v in flags):
                raise ValueError('bounded boolean flags required')
            unhealthy = sum(flags)
            self.reply(200, {'result': {'unhealthy': unhealthy, 'reviewed': len(flags),
                'message': 'Thank you. Please ask the owner to review the affected components.' if unhealthy else 'No integrity failure reported.',
                'repair_authorized': False}})
        except PermissionError:
            self.reply(403, {'error':'permission denied'})
        except (ValueError, KeyError, TypeError, UnicodeError):
            self.reply(400, {'error':'invalid diagnostic request'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            self.reply(500, {'error':'internal error'})


def main():
    p = argparse.ArgumentParser(); p.add_argument('--db', required=True); p.add_argument('--port', type=int, default=0)
    p.add_argument('--capacity', type=int, default=1); args = p.parse_args()
    token = os.environ.get('LB_WORKER_TOKEN', '')
    if len(token) < 32 or not token.isascii():
        p.error('LB_WORKER_TOKEN requires at least 32 ASCII characters')
    b = LeasedBringer(args.db, args.capacity)
    s = Server(args.port, b, token); s.RequestHandlerClass = DiagnosticHandler
    print(json.dumps({'port': s.server_port}), flush=True)
    try:
        s.serve_forever()
    finally:
        s.server_close(); b.close()

if __name__ == '__main__':
    main()
