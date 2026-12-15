"""Demonstrate approved recovery using only a temporary simulated application."""
from pathlib import Path
from tempfile import TemporaryDirectory
from secrets import token_urlsafe
from perennial import Perennial

with TemporaryDirectory() as folder:
    token = token_urlsafe(32)
    p = Perennial(Path(folder)/'demo.db', token)
    p.register(token, 'simulated-editor', {'document':'Good draft', 'cursor':10})
    snapshot = p.checkpoint(token,'simulated-editor','known-good')
    p.write(token,'simulated-editor',{'document':'Accidentally overwritten','cursor':0})
    print('Before:',p.read(token,'simulated-editor'))
    plan = p.plan_restore(token,'simulated-editor',snapshot)
    print('Restore proposed; no changes made yet.')
    # The simulation explicitly approves this recovery, not real software.
    p.confirm_restore(token,plan['approval'])
    print('After explicit approval:',p.read(token,'simulated-editor'))
    p.set_mode(token,'simulated-editor','dormant')
    print('Dormancy:',p.status(token,'simulated-editor'))
    print('Events:',[event['action'] for event in p.journal(token)])
    p.close()
