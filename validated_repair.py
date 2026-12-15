"""Owner-approved repair of simulated arithmetic source components.
No eval, exec, import, subprocess, filesystem writes or OS-level sandbox claims.
Only a tiny, bounded AST grammar is interpreted; all other Python is rejected.
"""
import ast
import operator
from perennial import digest, encode
from regeneration import _source

LIMIT = 1_000_000
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def bounded(n):
    if type(n) is not int or abs(n) > LIMIT:
        raise ValueError('integer out of bounds')
    return n


def parse(data):
    if len(data) > 4096:
        raise ValueError('source too large for restricted validator')
    try:
        tree = ast.parse(data.decode('utf-8'))
    except (SyntaxError, UnicodeError, RecursionError) as e:
        raise ValueError('invalid source') from e
    if sum(1 for _ in ast.walk(tree)) > 64 or len(tree.body) != 1 or type(tree.body[0]) is not ast.FunctionDef:
        raise ValueError('expected one transform function')
    f = tree.body[0]; a = f.args
    if (f.name != 'transform' or f.decorator_list or f.returns or f.type_comment or getattr(f,'type_params',[]) or
        a.posonlyargs or len(a.args) != 1 or a.args[0].arg != 'x' or a.args[0].annotation or a.vararg or a.kwarg or
        a.kwonlyargs or a.defaults or len(f.body) != 1 or type(f.body[0]) is not ast.Return):
        raise ValueError('only def transform(x): return expression is permitted')
    def check(node):
        if type(node) is ast.Constant:
            bounded(node.value)
        elif type(node) is ast.Name and node.id == 'x' and type(node.ctx) is ast.Load:
            pass
        elif type(node) is ast.BinOp and type(node.op) in OPS:
            check(node.left); check(node.right)
        elif type(node) is ast.UnaryOp and type(node.op) is ast.USub:
            check(node.operand)
        else:
            raise ValueError('unsupported expression')
    expr = f.body[0].value; check(expr)
    return expr


def execute_restricted(expr, x):
    x = bounded(x)
    def run(n):
        if type(n) is ast.Constant: return bounded(n.value)
        if type(n) is ast.Name: return x
        if type(n) is ast.UnaryOp: return bounded(-run(n.operand))
        return bounded(OPS[type(n.op)](run(n.left), run(n.right)))
    return run(expr)


def _vectors(vectors):
    if not isinstance(vectors, (list, tuple)) or not 2 <= len(vectors) <= 16:
        raise ValueError('provide 2–16 owner-selected cases')
    result = []
    for pair in vectors:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError('expected input/output pair')
        result.append([bounded(pair[0]), bounded(pair[1])])
    if len({p[0] for p in result}) != len(result):
        raise ValueError('distinct test inputs required')
    return result


def _review(p, app, checkpoint, vectors, validator="restricted-arithmetic-v1"):
    row = p._app(app)
    if row['mode'] != 'dormant':
        raise PermissionError('owner must put component in dormancy first')
    target = p._snap(app, checkpoint)
    data = _source(target)
    if validator == 'restricted-arithmetic-v1':
        expr = parse(data); cases = _vectors(vectors)
        results = [execute_restricted(expr, x) for x, _ in cases]
        if results != [y for _, y in cases]:
            raise ValueError('candidate failed owner-supplied behavioral checks')
    elif validator == 'record-transform-v1':
        from record_validator import validate
        cases, results = validate(data, vectors)
    else:
        raise ValueError('unsupported validator')
    return {'component': app, 'checkpoint': checkpoint, 'revision': row['rev'],
            'current_sha256': digest(row['state']), 'current_recorded_sha256': row['hash'],
            'target_sha256': target['hash'], 'source_sha256': digest(data),
            'cases': cases, 'results': results, 'mode': 'dormant', 'validator': validator}, target, row


def review_repair(p, token, app, checkpoint, vectors, *, validator="restricted-arithmetic-v1"):
    with p.tx():
        p._auth(token)
        return _review(p, app, checkpoint, vectors, validator)[0]


def apply_repair(p, token, app, checkpoint, vectors, *, approved_review, confirm=False, validator="restricted-arithmetic-v1"):
    """Revalidate in one transaction, preserve intact prior state, stay dormant.
    Rollback requires a new review and approval targeting the returned snapshot.
    Corrupt previous bytes are not checkpointed. This modifies simulated DB only.
    """
    if confirm is not True:
        raise PermissionError('explicit repair confirmation required')
    with p.tx():
        p._auth(token)
        review, target, row = _review(p, app, checkpoint, vectors, validator)
        if encode(approved_review) != encode(review):
            raise PermissionError('review no longer matches current state')
        return _apply_review(p, app, checkpoint, review, target, row)


def _apply_review(p, app, checkpoint, review, target, row):
    """Internal helper; caller holds an authenticated write transaction."""
    if target['hash'] == digest(row['state']) == row['hash']:
        raise ValueError('component already matches checkpoint')
    rollback = None
    if digest(row['state']) == row['hash']:
        rollback = p._snapshot(row, 'before_validated_repair')
    else:
        p._event(app, 'corrupt_state_not_checkpointed')
    p.db.execute('UPDATE apps SET state=?,hash=?,rev=rev+1 WHERE id=?', (target['state'], target['hash'], app))
    p.db.execute('DELETE FROM plans WHERE app=?', (app,))
    updated = p._app(app); p._verify(updated)
    if updated['hash'] != review['target_sha256'] or updated['mode'] != 'dormant':
        raise ValueError('post-repair verification failed')
    p._event(app, 'validated_repair', str(checkpoint))
    return {'component': app, 'revision': updated['rev'], 'rollback_checkpoint': rollback,
            'mode': updated['mode'], 'resumed': False, 'source_executed_as_python': False,
            'validated_cases': len(review['cases'])}
