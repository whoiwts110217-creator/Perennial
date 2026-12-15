"""Bounded declarative record transformations. No Python execution or IO."""
import json
import re

IDENT = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,39}\Z')


def field(value):
    if type(value) is not str or not IDENT.fullmatch(value):
        raise ValueError('invalid field name')
    return value


def scalar(value):
    if value is None or type(value) is bool:
        return value
    if type(value) is int and abs(value) <= 1_000_000:
        return value
    if type(value) is str and len(value) <= 256 and not any(ord(c)<32 for c in value):
        return value
    raise ValueError('unsupported scalar')


def record(value):
    if type(value) is not dict or len(value)>32:
        raise ValueError('expected bounded flat record')
    return {field(k):scalar(v) for k,v in value.items()}


def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result: raise ValueError('duplicate JSON key')
        result[k]=v
    return result


def parse_record(data):
    if len(data)>4096: raise ValueError('component too large')
    try: obj=json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    except (UnicodeError, RecursionError) as e: raise ValueError('invalid component') from e
    if type(obj) is not dict or set(obj)!={'format','operations'} or obj['format']!='record-transform-v1':
        raise ValueError('unsupported component format')
    ops=obj['operations']
    if type(ops) is not list or not 1<=len(ops)<=16: raise ValueError('invalid operations')
    for op in ops:
        if type(op) is not dict: raise ValueError('invalid operation')
        kind=op.get('op')
        if kind=='rename' and set(op)=={'op','from','to'}:
            if field(op['from'])==field(op['to']): raise ValueError('rename must change name')
        elif kind=='select' and set(op)=={'op','fields'}:
            fs=op['fields']
            if type(fs) is not list or not 1<=len(fs)<=32: raise ValueError('invalid selection')
            if len(set(map(field,fs)))!=len(fs): raise ValueError('duplicate field')
        elif kind=='default' and set(op)=={'op','field','value'}:
            field(op['field']); scalar(op['value'])
        elif kind=='trim' and set(op)=={'op','field'}: field(op['field'])
        else: raise ValueError('unsupported operation')
    return ops


def transform(ops, value):
    result=record(value)
    for op in ops:
        kind=op['op']
        if kind=='rename':
            a,b=op['from'],op['to']
            if a not in result or b in result: raise ValueError('missing source or conflicting field')
            result[b]=result.pop(a)
        elif kind=='select':
            if any(k not in result for k in op['fields']): raise ValueError('missing selected field')
            result={k:result[k] for k in op['fields']}
        elif kind=='default': result.setdefault(op['field'],op['value'])
        elif kind=='trim':
            v=result.get(op['field'])
            if type(v) is not str: raise ValueError('trim requires text')
            result[op['field']]=v.strip()
        else: raise ValueError('invalid operation')
        result=record(result)
    return result


def validate(data, vectors):
    ops=parse_record(data)
    if type(vectors) not in (list,tuple) or not 2<=len(vectors)<=16: raise ValueError('provide 2–16 cases')
    cases=[]; results=[]; seen=set()
    for pair in vectors:
        if type(pair) not in (tuple,list) or len(pair)!=2: raise ValueError('invalid case')
        x,y=map(record,pair)
        key=json.dumps(x,sort_keys=True)
        if key in seen: raise ValueError('distinct cases required')
        seen.add(key); cases.append([x,y]); results.append(transform(ops,x))
    # JSON comparison distinguishes booleans from integers.
    if any(json.dumps(r,sort_keys=True)!=json.dumps(y,sort_keys=True) for r,(_,y) in zip(results,cases)):
        raise ValueError('candidate failed owner-supplied behavioral checks')
    return cases,results
