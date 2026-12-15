"""Owner-supplied dependency graph; consistent read-only health snapshot."""
import json
from health import _valid
from perennial import encode, digest


def validate_graph(graph):
    if not isinstance(graph, dict) or not 1 <= len(graph) <= 100:
        raise ValueError('graph must contain 1–100 components')
    for name, deps in graph.items():
        if not isinstance(name, str) or not name or not isinstance(deps, (list, tuple)):
            raise ValueError('invalid component or dependency list')
        if any(not isinstance(d, str) or d not in graph for d in deps):
            raise ValueError('unknown dependency')
        if len(set(deps)) != len(deps):
            raise ValueError('duplicate dependency')
    ordered, visiting, visited = [], set(), set()
    def visit(name):
        if name in visiting:
            raise ValueError('dependency cycle')
        if name in visited:
            return
        visiting.add(name)
        for dep in graph[name]:
            visit(dep)
        visiting.remove(name)
        visited.add(name)
        ordered.append(name)
    for name in graph:
        visit(name)
    return ordered


def _report(perennial, graph, ordered):
    components = {}
    for name in ordered:
        row = perennial._app(name)
        healthy = _valid(row['state'], row['hash'])
        blocked = [d for d in graph[name] if not components[d]['available']]
        components[name] = {'healthy': healthy, 'mode': row['mode'],
                            'revision': row['rev'], 'blocked_by': blocked,
                            'available': healthy and row['mode'] == 'active' and not blocked}
    return {'components': components, 'dependency_order': ordered,
        'repair_review_order': [n for n in ordered if not components[n]['healthy'] and components[n]['mode'] != 'stopped'],
        'automatic_repair': False}

def dependency_report(perennial, owner_token, graph):
    ordered = validate_graph(graph)
    with perennial.tx():
        perennial._auth(owner_token)
        return _report(perennial, graph, ordered)


GRAPH_KEY = 'dependency_graph_v1'


def save_graph(perennial, owner_token, graph, *, expected_revision=0):
    """Explicit owner action; compare-and-swap prevents stale configuration writes."""
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError('invalid expected revision')
    validate_graph(graph)
    graph = json.loads(encode(graph))
    order = validate_graph(graph)
    with perennial.tx():
        perennial._auth(owner_token)
        for name in order:
            perennial._app(name)
        row = perennial.db.execute('SELECT value FROM meta WHERE key=?', (GRAPH_KEY,)).fetchone()
        revision = json.loads(row[0])['revision'] if row else 0
        if revision != expected_revision:
            raise PermissionError('dependency configuration changed')
        record = {'revision': revision + 1, 'graph': graph, 'sha256': digest(encode(graph))}
        perennial.db.execute('INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (GRAPH_KEY, encode(record).decode()))
        perennial._event('', 'dependency_graph_saved', str(record['revision']))
        return record


def stored_report(perennial, owner_token):
    """Load configuration and report in the same transaction; never mutate state."""
    with perennial.tx():
        perennial._auth(owner_token)
        row = perennial.db.execute('SELECT value FROM meta WHERE key=?', (GRAPH_KEY,)).fetchone()
        if row is None:
            raise KeyError('no saved dependency graph')
        record = json.loads(row[0])
        graph = record['graph']
        if record['sha256'] != digest(encode(graph)):
            raise ValueError('dependency configuration integrity mismatch')
        order = validate_graph(graph)
        return {'graph_revision': record['revision'], **_report(perennial, graph, order)}
