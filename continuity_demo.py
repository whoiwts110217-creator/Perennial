"""Reproducible local source preservation and monitoring demonstration."""
import json
import secrets
import tempfile
import threading
from pathlib import Path
from perennial import Perennial
from dependencies import save_graph
from monitor import monitor
from regeneration import review_source, stage_source

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    token = secrets.token_urlsafe(32)
    db = root/'demo.db'
    p = Perennial(db, token)
    try:
        p.register(token, 'core', {'kind': 'source-text', 'source': 'def hello():\n    return "Hello"\n'})
        snap = p.checkpoint(token, 'core')
        p.register(token, 'interface', {'ready': True})
        save_graph(p, token, {'core': [], 'interface': ['core']})
    finally:
        p.close()
    p = Perennial(db, token)
    try:
        stop = threading.Event()
        def emit(event):
            print(json.dumps(event, sort_keys=True))
            if event['sample'] == 1:
                p.db.execute('UPDATE apps SET state=? WHERE id=?', (b'corrupted simulation', 'core'))
            else:
                stop.set()
        monitor(p, token, stop, emit, interval=.05, max_samples=5)
        review = review_source(p, token, 'core', snap)
        result = stage_source(p, token, 'core', snap, root/'recovered-source.txt', approved_review=review, confirm=True)
        result['destination'] = 'recovered-source.txt (temporary demo)'
        print(json.dumps(result, sort_keys=True))
        assert (root/'recovered-source.txt').read_text() == 'def hello():\n    return "Hello"\n'
        assert not p.status(token, 'core')['integrity_ok']
        print('Verified exact source bytes; no execution, installation or live repair.')
    finally:
        p.close()
