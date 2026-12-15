"""Reproducible local-only group recovery and failure injection demo."""
import json
import secrets
import sqlite3
import tempfile
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph, stored_report
from group_repair import review_group, apply_group


def main():
    with tempfile.TemporaryDirectory() as tmp:
        token=secrets.token_hex(24); p=Perennial(Path(tmp)/'demo.db',token)
        try:
            graph={'core':[],'api':['core'],'ui':['api']}; requests={}
            good={'kind':'source-text','source':'def transform(x): return x + 1'}
            old={'kind':'source-text','source':'def transform(x): return x + 2'}
            for name in graph:
                p.register(token,name,good); snap=p.checkpoint(token,name)
                if name!='ui':
                    p.write(token,name,old); requests[name]={'checkpoint':snap,'vectors':[[1,2],[5,6]],'validator':'restricted-arithmetic-v1'}
                p.set_mode(token,name,'dormant')
            save_graph(p,token,graph); review=review_group(p,token,requests)
            p.db.execute("CREATE TRIGGER demo_failure BEFORE INSERT ON events WHEN NEW.action='validated_repair' AND NEW.app='api' BEGIN SELECT RAISE(ABORT,'simulated second component failure'); END")
            try:
                apply_group(p,token,requests,approved_review=review,confirm=True)
            except sqlite3.IntegrityError:
                assert all(p.read(token,n)==old for n in requests)
                print('Injected second-component failure: entire group transaction rolled back.')
            else: raise AssertionError('failure injection did not fire')
            p.db.execute('DROP TRIGGER demo_failure')
            result=apply_group(p,token,requests,approved_review=review,confirm=True)
            assert all(p.read(token,n)==good for n in requests)
            assert result['complete_rollback_available'] and not result['resumed']
            print(json.dumps(result,sort_keys=True))
            for n in graph: p.set_mode(token,n,'active')
            assert all(c['available'] for c in stored_report(p,token)['components'].values())
            print('Three components available after explicit owner resumption.')
        finally: p.close()

if __name__=='__main__': main()
