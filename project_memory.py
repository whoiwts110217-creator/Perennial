"""Read-only bootstrap analysis and local append-only observations; never execute notes."""
import argparse
from contextlib import closing
import json
import re
import sqlite3
from pathlib import Path
from bootstrap import inspect_archive, BootstrapError, sha

MAX_CANDIDATES = 4000
ACTIONS = r'publish|deploy|delete|remove|merge|install|execute|run|restore|enable|disable'
DIRECTIVE = re.compile(rf'^(?:(do not|never)\s+)?({ACTIONS})(?:\s+(.{{1,180}}?))?[.!]?$', re.I)
CHECK = re.compile(r'^\s*[-*+]\s+\[([ xX])\]\s+(.+)$')
HEADING = re.compile(r'^#{1,6}\s+(.+?)\s*$')
SECTION = re.compile(r'^(?:next (?:steps|tasks|priorities|development priorities)|todo|to do|unfinished(?: work| tasks)?|goals|objectives|decisions|blockers|limitations|completed(?: work| tasks)?|requirements)\s*:?$', re.I)
INLINE_NEXT = re.compile(r'(?:^|(?<=[.!?])\s+)Next:\s*(.+)$', re.I)
BULLET = re.compile(r'^\s*(?:[-*+] |\d+\. )(.+)$')

def normalized(value):
    return ' '.join(value.casefold().strip().rstrip('.!').split())

def candidates(report):
    result, omitted = [], 0
    for note in report['preserved_text']:
        if note['kind'] not in {'instruction', 'history'}:
            continue
        section = None
        fence = None
        for lineno, raw in enumerate(note['text'].splitlines(), 1):
            line = raw.strip()
            if line.startswith(('```','~~~')):
                marker = line[:3]
                if fence is None: fence = marker
                elif fence == marker: fence = None
                continue
            if fence: continue
            head = HEADING.fullmatch(line)
            if head:
                section = head[1] if SECTION.fullmatch(head[1]) else None
                continue
            found = []
            check = CHECK.fullmatch(raw)
            bullet = BULLET.fullmatch(raw)
            content = check[2] if check else bullet[1] if bullet else line
            if check:
                found.append({'kind':'task','state':'reported_done' if check[1].lower() == 'x' else 'reported_open','subject':normalized(content)})
            elif section and bullet:
                found.append({'kind':'section_item','section':section,'subject':normalized(content)})
            next_note = INLINE_NEXT.search(line)
            if next_note:
                found.append({'kind':'section_item','section':'Next','subject':normalized(next_note[1])})
            directive = DIRECTIVE.fullmatch(content)
            if directive:
                found.append({'kind':'directive','polarity':'prohibit' if directive[1] else 'request','action':directive[2].lower(),'subject':normalized(directive[3] or '')})
            if note['kind']=='history' and line.startswith('{'):
                try: record=json.loads(line)
                except (ValueError, RecursionError): record=None
                if isinstance(record,dict) and isinstance(record.get('version'),str):
                    found.append({'kind':'history_record','reported_version':record['version'],'reported_date':record.get('date') if isinstance(record.get('date'),str) else None})
            for item in found:
                if len(result)>=MAX_CANDIDATES:
                    omitted+=1; continue
                result.append({**item,'archive_sha256':report['archive_sha256'],'path':note['path'],'line':lineno,'text':raw,'authority':'unverified imported content'})
    return {'items':result,'omitted':omitted,'semantic_comprehension_verified':False}

def relative_inventory(report, strip_root=False):
    entries=report['inventory']
    roots={e['path'].split('/')[0] for e in entries}
    if strip_root and (len(roots)!=1 or any('/' not in e['path'] for e in entries)):
        raise BootstrapError('explicit root stripping requires one shared enclosing directory')
    return {e['path'].split('/',1)[1] if strip_root else e['path']:e for e in entries}

def compare(older, newer, strip_root=False):
    a,b=relative_inventory(older,strip_root),relative_inventory(newer,strip_root)
    common=a.keys() & b.keys()
    left,right=candidates(older),candidates(newer)
    # Group opposite claims instead of forming a quadratic Cartesian product.
    groups={}
    for side, extracted in [('earlier_input',left),('later_input',right)]:
        for i in extracted['items']:
            if i['kind']=='directive': key=('directive',i['action'],i['subject']); state=i['polarity']
            elif i['kind']=='task': key=('task',i['subject']); state=i['state']
            else: continue
            groups.setdefault(key,{}).setdefault(state,[]).append({'input':side,**i})
    conflicts=[{'key':list(k),'claims':v,'resolution':'owner review required'} for k,v in sorted(groups.items()) if len(v)>1]
    return {'schema':'perennial.comparison.v1','earlier_input':older['archive_sha256'],'later_input':newer['archive_sha256'],'root_stripped':strip_root,
            'added':sorted(b.keys()-a.keys()),'absent_in_later_input':sorted(a.keys()-b.keys()),'changed':sorted(p for p in common if a[p]['sha256']!=b[p]['sha256']),'unchanged':sorted(p for p in common if a[p]['sha256']==b[p]['sha256']),
            'candidate_conflicts':conflicts,'candidate_counts':[len(left['items']),len(right['items'])],'candidate_omissions':[left['omitted'],right['omitted']],
            'gaps':[older['gaps'],newer['gaps']],'chronology_verified':False,'execution_authorized':False,'note':'Input order is supplied by operator; absence is not proof of deletion. Conflicts are exact normalized text heuristics, not resolved or exhaustive.'}

class ProjectMemory:
    def __init__(self,path):
        self.path=Path(path)
        with closing(self.connect()) as db, db:
            db.executescript('''CREATE TABLE IF NOT EXISTS observations(
              id INTEGER PRIMARY KEY, project TEXT NOT NULL, label TEXT NOT NULL,
              archive_sha TEXT NOT NULL, report_json TEXT NOT NULL, report_sha TEXT NOT NULL,
              UNIQUE(project,label));
              CREATE TRIGGER IF NOT EXISTS observations_no_update BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'append-only'); END;
              CREATE TRIGGER IF NOT EXISTS observations_no_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'append-only'); END;''')
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.execute('PRAGMA recursive_triggers=ON')
        return db
    def ingest(self,project,label,archive,expected_sha256=None):
        for value in (project,label):
            if not isinstance(value,str) or not value.strip() or len(value)>200 or any(ord(c)<32 for c in value):
                raise BootstrapError('invalid project or label')
        report=inspect_archive(archive,expected_sha256)
        payload=json.dumps(report,sort_keys=True,ensure_ascii=True,separators=(',',':'))
        with closing(self.connect()) as db, db:
            cursor=db.execute('INSERT INTO observations(project,label,archive_sha,report_json,report_sha) VALUES(?,?,?,?,?)',(project,label,report['archive_sha256'],payload,sha(payload.encode())))
            return cursor.lastrowid
    def get(self,project,label):
        with closing(self.connect()) as db:
            row=db.execute('SELECT archive_sha,report_json,report_sha FROM observations WHERE project=? AND label=?',(project,label)).fetchone()
        if row is None: raise BootstrapError('unknown project checkpoint')
        digest,payload,expected=row
        if sha(payload.encode())!=expected: raise BootstrapError('stored report integrity failure')
        report=json.loads(payload)
        if report['archive_sha256']!=digest: raise BootstrapError('stored archive reference mismatch')
        return report
    def timeline(self,project):
        with closing(self.connect()) as db:
            rows=db.execute('SELECT id,label,archive_sha FROM observations WHERE project=? ORDER BY id',(project,)).fetchall()
        return [{'observation_id':i,'label':label,'archive_sha256':digest} for i,label,digest in rows]
    def handoff(self,project,earlier,later,strip_root=False):
        a,b=self.get(project,earlier),self.get(project,later)
        return {'schema':'perennial.project_handoff.v1','project':project,'observations':self.timeline(project),'comparison':compare(a,b,strip_root),'current_candidates':candidates(b),'earlier_candidates':candidates(a),'current_preserved_text':b['preserved_text'],'earlier_preserved_text':a['preserved_text'],'original_archives_required':True,'execution_authorized':False,'semantic_comprehension_verified':False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--database',required=True); p.add_argument('--project',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    add=sub.add_parser('ingest'); add.add_argument('label'); add.add_argument('archive'); add.add_argument('--expected-sha256')
    sub.add_parser('timeline')
    diff=sub.add_parser('handoff'); diff.add_argument('earlier'); diff.add_argument('later'); diff.add_argument('--strip-root',action='store_true'); diff.add_argument('--output',required=True,type=Path)
    args=p.parse_args(); memory=ProjectMemory(args.database)
    if args.command=='ingest': print(memory.ingest(args.project,args.label,args.archive,args.expected_sha256))
    elif args.command=='timeline': print(json.dumps(memory.timeline(args.project),indent=2))
    else:
        result=memory.handoff(args.project,args.earlier,args.later,args.strip_root)
        with args.output.open('x',encoding='utf-8') as f: json.dump(result,f,indent=2,ensure_ascii=True); f.write('\n')

if __name__=='__main__': main()
