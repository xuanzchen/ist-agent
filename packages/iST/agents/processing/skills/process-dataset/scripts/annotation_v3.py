"""Sequential source annotation v3. Magenta owns sessions; this code owns gates."""
import argparse
import copy
import json
import os
from pathlib import Path
import tempfile

import yaml

import annotation as legacy
from source_inventory import inventory, sources, revision
from ist_runtime import bundle, pipeline

RECORD_SCHEMA = Path(__file__).resolve().parents[1] / 'references/annotation-v3.schema.json'
save, digest = legacy.save, legacy.digest


def record_errors(value, kind):
    from jsonschema import Draft202012Validator
    schema = json.loads(RECORD_SCHEMA.read_text())
    schema['$ref'] = '#/$defs/' + kind
    return [{'field': '/' + '/'.join(map(str, e.absolute_path)), 'message': e.message}
            for e in Draft202012Validator(schema).iter_errors(value)]


def policy_digest():
    paths = [Path(__file__), Path(legacy.__file__), RECORD_SCHEMA, bundle.SCHEMA,
             pipeline.SCHEMA, pipeline.EXECUTION_SCHEMA, Path(bundle.__file__), Path(pipeline.__file__),
             Path(__file__).with_name('source_inventory.py'),
             RECORD_SCHEMA.with_name('annotate-v3.md'),
             pipeline.SCHEMA.with_name('pipeline-contract.md'), Path(__file__).resolve().parents[1] / 'SKILL.md',
             Path(__file__).resolve().parents[3] / 'annotation.mts',
             Path(__file__).resolve().parents[3] / 'annotation-prompts.mts']
    return bundle.fingerprint({str(p): digest(p) for p in paths})


def write_yaml(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.annotation-' + path.name)
    temporary.write_text(yaml.safe_dump(value, sort_keys=False))
    os.replace(temporary, path)


def initialize(root, work, max_rounds=48, max_attempts=4, max_tools=800, max_seconds=4500):
    if any(type(v) is not int or v < 1 for v in (max_rounds, max_attempts, max_tools, max_seconds)):
        raise ValueError('Annotation budgets must be positive integers')
    if (root / pipeline.PUBLISHING).exists():
        raise ValueError('Incomplete publication; resume its original task')
    index = inventory(root)
    index['original_contracts'] = bundle.hashes(root)
    work.mkdir()
    (work / 'rounds').mkdir()
    (work / 'before').mkdir()
    for name, value in index['original_contracts'].items():
        if value is not None:
            destination = work / 'before' / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(bundle.local_file(root, name).read_bytes())
    save(work / 'index.json', index)
    templates = legacy.scaffold(index, root.name)
    science, execution = templates['pipeline.yaml'], templates['execution.yaml']
    science.update(version=3, modules=[], steps=[], workflows=[], coverage=[], unknowns=[])
    execution.update(version=2, backend='unknown', entrypoints=[], locations={}, bindings=[], tasks=[], unknowns=[])
    # Preserve provenance even when upgrading legacy scientific contracts.
    if (root / 'pipeline.yaml').exists():
        original = pipeline.load(root / 'pipeline.yaml')
        for key in ('name', 'assays', 'source', 'authorship', 'publications', 'history', 'environment'):
            if isinstance(original, dict) and key in original:
                science[key] = copy.deepcopy(original[key])
        science['source']['revision'] = index['revision']
        if isinstance(original, dict) and original.get('version') == 3:
            science = copy.deepcopy(original)
            science['source']['revision'] = index['revision']
            execution = pipeline.load(root / 'execution.yaml')
            for name in bundle.members(root)[2:]:
                target = work / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(bundle.local_file(root, name).read_bytes())
    for value in (science, execution):
        value['validation'] = {'status': 'unvalidated', 'scope': 'Source annotation only; no native execution', 'evidence': []}
    write_yaml(work / 'pipeline.yaml', science)
    write_yaml(work / 'execution.yaml', execution)
    save(work / 'state.json', {
        'version': 3, 'pipeline': str(root), 'inventory_sha256': digest(work / 'index.json'),
        'policy_sha256': policy_digest(), 'rounds': 0, 'max_rounds': max_rounds,
        'max_attempts': max_attempts, 'max_tools': max_tools, 'max_seconds': max_seconds,
        'usage': {'tools': 0, 'seconds': 0.0}, 'attempts': {}, 'status': 'active',
        'pending': None, 'reviews': {}, 'repairs': {}, 'scope_requests': [],
        'publication': None, 'published_sha256': None, 'error': None})
    return {'version': 3, 'source_files': len(index['files']), 'candidates': len(index['candidates'])}


def state_at(work):
    state = json.loads((work / 'state.json').read_text())
    if state.get('version') != 3:
        raise ValueError('This helper requires a v3 task')
    if digest(work / 'index.json') != state['inventory_sha256'] or policy_digest() != state['policy_sha256']:
        raise ValueError('Source inventory or annotation policy changed; start a new task')
    return state


def scope_at(work):
    return json.loads((work / 'scope.json').read_text())


def scope_errors(work):
    index = json.loads((work / 'index.json').read_text())
    try:
        scope = scope_at(work)
        errors = record_errors(scope, 'scope')
        if errors:
            return errors
    except (OSError, ValueError, TypeError) as exc:
        return [{'field': '/scope', 'message': str(exc)}]
    def gap(field, message):
        errors.append({'field': field, 'message': message})
    ids = [m['id'] for m in scope['modules']]
    if len(ids) != len(set(ids)):
        gap('/modules', 'Duplicate module ID')
    modules = {m['id']: m for m in scope['modules']}
    for module in scope['modules']:
        if set(module['sources']) - index['files'].keys():
            gap('/modules/' + module['id'], 'Module sources must be inventoried native files')
        if set(module['depends_on']) - modules.keys() or module['id'] in module['depends_on']:
            gap('/modules/' + module['id'], 'Invalid module dependencies')
        if 'contracts/' + module['id'] + '.yaml' in index['files']:
            gap('/modules/' + module['id'], 'Module destination collides with native source')
    visiting, visited = set(), set()
    def visit(mid):
        if mid in visiting:
            gap('/modules/' + mid, 'Module dependency cycle; group mutually dependent code or move shared facts to overview')
            return
        if mid in visited:
            return
        visiting.add(mid)
        for dep in modules[mid]['depends_on']:
            if dep in modules:
                visit(dep)
        visiting.remove(mid)
        visited.add(mid)
    for mid in modules:
        visit(mid)
    if set(scope['shared_sources']) - index['files'].keys():
        gap('/shared_sources', 'Shared sources must be inventoried native files')
    rows = {r['path']: r for r in scope['coverage']}
    if len(rows) != len(scope['coverage']):
        gap('/coverage', 'Duplicate source coverage row')
    expected = {c['path'] for c in index['candidates']}
    if expected - rows.keys():
        gap('/coverage', 'Unaccounted source candidates: ' + ', '.join(sorted(expected - rows.keys())))
    for path, row in rows.items():
        if path not in index['files'] or set(row['modules']) - modules.keys():
            gap('/coverage/' + path, 'Unknown source or module')
        for mid in row['modules']:
            if mid in modules and path not in modules[mid]['sources'] and path not in scope['shared_sources']:
                gap('/coverage/' + path, 'Coverage owner does not include this source')
        if row['status'] == 'included' and not row['modules'] and path not in scope['shared_sources']:
            gap('/coverage/' + path, 'Included source needs a module owner or overview/shared ownership')
        if row['status'] == 'excluded' and row['modules']:
            gap('/coverage/' + path, 'Excluded source cannot have annotation owners')
    for mid, spec in modules.items():
        for path in spec['sources']:
            if path not in rows or rows[path]['status'] == 'excluded' or mid not in rows[path]['modules']:
                gap('/coverage/' + path, 'Assigned module source must have matching coverage: ' + mid)
    return errors


def module_path(work, mid):
    return work / 'contracts' / (mid + '.yaml')


def module_index(work):
    """Derive membership, descriptions and exports from their authoritative owners."""
    scope = scope_at(work)
    index = []
    for spec in scope['modules']:
        path = module_path(work, spec['id'])
        try:
            doc = pipeline.load(path)
            steps = [s['id'] for s in doc.get('steps', [])]
            tasks = [t['id'] for t in doc.get('execution', {}).get('tasks', [])]
        except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
            steps, tasks = [], []
        index.append({'id': spec['id'], 'path': str(path.relative_to(work)), 'description': spec['description'],
                      'depends_on': spec['depends_on'], 'steps': steps, 'tasks': tasks})
    return index


def sync_index(work):
    """Only update declared membership/export indexes; never rewrite science."""
    science = pipeline.load(work / 'pipeline.yaml')
    science['modules'], science['coverage'] = module_index(work), scope_at(work)['coverage']
    write_yaml(work / 'pipeline.yaml', science)


def index_errors(work):
    science = pipeline.load(work / 'pipeline.yaml')
    errors = []
    if science['modules'] != module_index(work):
        errors.append({'field': '/modules', 'message': 'Module index is code-maintained from scope.json and module exports. Request needs_scope for scope/description changes; request the module owner for export changes.'})
    if science['coverage'] != scope_at(work)['coverage']:
        errors.append({'field': '/coverage', 'message': 'Coverage is code-maintained from scope.json; request needs_scope to change it'})
    return errors


def scope_finding(finding):
    """Route overview-owned scope/index findings to the scope editor, not assembly."""
    import re
    return finding['target'] == 'overview' and re.match(
        r'^(?:pipeline(?:\.yaml)?[./])?(?:scope(?:\.json)?|modules|coverage|shared_sources)(?:[./\[]|$)',
        finding['field'].lstrip('/')) is not None


def invalidate_reviews(work, state, unit, *, scope_only=False):
    state['reviews'].pop(unit, None)
    for target, record in list(state['reviews'].items()):
        review = json.loads((work / record['path']).read_text())
        if any(f['target'] == unit and f['severity'] == 'error' and (not scope_only or scope_finding(f))
               for f in review['findings']):
            state['reviews'].pop(target)


def module_template(mid):
    return {'version': 1, 'id': mid, 'steps': [],
            'execution': {'locations': {}, 'bindings': [], 'tasks': []}, 'evidence': [], 'unknowns': []}


def evidence_errors(root, work, document):
    index = json.loads((work / 'index.json').read_text())
    errors = []
    for anchor in bundle.walk_anchors(document):
        if anchor['path'] not in index['files']:
            errors.append({'field': '/evidence', 'message': 'Evidence must refer to inventoried source: ' + anchor['path']})
        else:
            errors.extend({'field': '/evidence/' + anchor['path'], 'message': e} for e in bundle.anchor_errors(root, anchor))
    if legacy.placeholders(document):
        errors.append({'field': '/', 'message': 'Replace TODO placeholders with source facts or explicit scoped unknowns'})
    # Permanent output cannot cite disposable task artifacts as evidence.
    if str(work) in json.dumps(document) or any(token in json.dumps(document) for token in ('.ist/tasks/', '.ist/sessions/')):
        errors.append({'field': '/evidence', 'message': 'Final contracts must not depend on disposable task artifacts'})
    return errors


def module_errors(root, work, mid, *, light=False):
    try:
        doc = pipeline.load(module_path(work, mid))
        errors = bundle.schema_errors(doc, 'module')
        if errors:
            return errors
        if doc['id'] != mid:
            errors.append({'field': '/id', 'message': 'Module ID differs from its scope'})
        ids = [s['id'] for s in doc['steps']]
        if len(ids) != len(set(ids)):
            errors.append({'field': '/steps', 'message': 'Duplicate scientific step ID'})
        if not doc['steps'] and not doc['execution']['tasks']:
            errors.append({'field': '/', 'message': 'Module must describe scientific steps or native execution tasks'})
        for step in doc['steps']:
            support = {f for a in step['evidence'] for f in a.get('supports', [])}
            required = {'algorithms', 'inputs', 'outputs'} | {k for k in ('parameters', 'checks') if step[k]}
            if required - support:
                errors.append({'field': '/steps/' + step['id'], 'message': 'Missing evidence coverage: ' + ', '.join(sorted(required - support))})
        if light:
            return errors
        errors.extend(evidence_errors(root, work, doc))
        spec = next(m for m in scope_at(work)['modules'] if m['id'] == mid)
        anchored = {a['path'] for a in bundle.walk_anchors(doc)}
        if set(spec['sources']) - anchored:
            errors.append({'field': '/evidence', 'message': 'Unaccounted assigned sources: ' + ', '.join(sorted(set(spec['sources']) - anchored))})
        for step in doc['steps']:
            for name in step['code']:
                bundle.local_file(root, name)
        for binding in doc['execution']['bindings']:
            location = binding['source']
            if isinstance(location, dict):
                errors.extend({'field': '/execution/bindings', 'message': e} for e in
                              bundle.anchor_errors(root, {'path': location['file'], 'lines': location['lines'],
                                                          **({'cell': location['cell']} if 'cell' in location else {})}))
        for location in [*doc['execution']['locations'].values(),
                         *(t['enabled_by'] for t in doc['execution']['tasks'] if isinstance(t.get('enabled_by'), dict))]:
            errors.extend({'field': '/execution/locations', 'message': e} for e in bundle.anchor_errors(root,
                {'path': location['file'], 'lines': location['lines'], **({'cell': location['cell']} if 'cell' in location else {})}))
        for task in doc['execution']['tasks']:
            for name in task['code']:
                bundle.local_file(root, name)
        # Each module owns both the science and its source bindings. Validate its
        # fragment without requiring the overview's still-unwritten workflows.
        dependencies, todo = {}, list(spec['depends_on'])
        specs = {m['id']: m for m in scope_at(work)['modules']}
        while todo:
            dep = todo.pop()
            if dep in dependencies:
                continue
            dependencies[dep] = pipeline.load(module_path(work, dep))
            todo.extend(specs[dep]['depends_on'])
        available_steps = {s['id']: s for d in [*dependencies.values(), doc] for s in d['steps']}
        available_tasks = {t['id']: t for d in [*dependencies.values(), doc] for t in d['execution']['tasks']}
        for kind, items in (('steps', doc['steps']), ('tasks', doc['execution']['tasks'])):
            local_ids = [item['id'] for item in items]
            if len(local_ids) != len(set(local_ids)):
                errors.append({'field': '/' + kind, 'message': 'Duplicate ' + kind + ' ID'})
            for other in specs:
                if other == mid or not module_path(work, other).exists():
                    continue
                other_doc = pipeline.load(module_path(work, other))
                exported = other_doc.get('steps', []) if kind == 'steps' else other_doc.get('execution', {}).get('tasks', [])
                if set(local_ids) & {item['id'] for item in exported}:
                    errors.append({'field': '/' + kind, 'message': 'IDs collide with module ' + other})
        bound = set()
        for binding in doc['execution']['bindings']:
            target = binding['target']
            if 'step' in target:
                owner = available_steps.get(target['step'])
                for key, group in (('parameter', 'parameters'), ('input', 'inputs'), ('output', 'outputs')):
                    if key in target and (owner is None or target[key] not in owner[group]):
                        errors.append({'field': '/execution/bindings', 'message': 'Unknown local/dependency target: ' + str(target)})
                if 'parameter' in target:
                    bound.add((target['step'], target['parameter']))
            if 'task' in binding and binding['task'] not in available_tasks:
                errors.append({'field': '/execution/bindings', 'message': 'Unknown local/dependency task'})
            elif 'task' in binding and 'step' in target and target['step'] not in available_tasks[binding['task']]['steps']:
                errors.append({'field': '/execution/bindings', 'message': 'Task does not execute the target step'})
        for step in doc['steps']:
            for name in step['parameters']:
                if (step['id'], name) not in bound:
                    errors.append({'field': '/steps/' + step['id'], 'message': 'Parameter has no module source binding: ' + name})
        visiting, visited = set(), set()
        def visit(tid):
            if tid in visiting:
                errors.append({'field': '/execution/tasks', 'message': 'Cyclic task dependencies'})
                return
            if tid in visited:
                return
            visiting.add(tid)
            for dep in available_tasks[tid].get('depends_on', []):
                if dep not in available_tasks:
                    errors.append({'field': '/execution/tasks', 'message': 'Task dependency needs a declared module dependency: ' + dep})
                else:
                    visit(dep)
            visiting.remove(tid)
            visited.add(tid)
        for task in doc['execution']['tasks']:
            if set(task['steps']) - available_steps.keys():
                errors.append({'field': '/execution/tasks', 'message': 'Step reference needs a declared module dependency'})
            visit(task['id'])
        return errors
    except (OSError, ValueError, TypeError, KeyError, StopIteration, yaml.YAMLError) as exc:
        return [{'field': '/', 'message': str(exc)}]


def complete_errors(root, work, *, light=False):
    errors = bundle.errors(work, source_root=None if light else root)
    if errors:
        return errors
    errors.extend(index_errors(work))
    if light:
        return errors
    view = bundle.read(work)
    index = json.loads((work / 'index.json').read_text())
    science, execution = view['contract'], view['execution_contract']
    for group, required in (('steps', {'algorithms', 'inputs', 'outputs'}), ('workflows', {'steps', 'inputs', 'outputs'})):
        for item in science[group]:
            support = {f for anchor in item['evidence'] for f in anchor.get('supports', [])}
            expected = required | ({k for k in ('parameters', 'checks') if item[k]} if group == 'steps' else set())
            if expected - support:
                errors.append({'field': '/' + group + '/' + item['id'],
                    'message': 'Missing evidence coverage: ' + ', '.join(sorted(expected - support))})
    if science['source']['revision'] != index['revision']:
        errors.append({'field': '/source', 'message': 'Source revision differs from the inventory'})
    for name, doc in (('pipeline.yaml', science), ('execution.yaml', execution)):
        errors.extend(evidence_errors(root, work, doc))
        if doc['validation']['status'] != 'unvalidated':
            errors.append({'field': '/' + name + '/validation', 'message': 'Source-only annotation must remain unvalidated'})
    if (work / 'before/pipeline.yaml').exists():
        before = pipeline.load(work / 'before/pipeline.yaml')
        if isinstance(before, dict):
            for key in ('authorship', 'publications'):
                if key in before and science[key] != before[key]:
                    errors.append({'field': '/' + key, 'message': 'Preserve original provenance; document corrections in history'})
            if any(item not in science['history'] for item in before.get('history', [])):
                errors.append({'field': '/history', 'message': 'Preserve prior history entries'})
    return errors


def integrity(root, work, state):
    if state['pipeline'] != str(root):
        raise ValueError('Task belongs to a different native pipeline')
    index = json.loads((work / 'index.json').read_text())
    original = index['original_contracts']
    publication = state['publication']
    expected = publication['files'] if publication else {}
    excluded = set(original) | set(expected)
    if sources(root, excluded=excluded) != index['files'] or revision(root) != index['revision']:
        raise ValueError('Native source changed; start a new task without modifying the old checkpoint')
    current = bundle.hashes(root, excluded)
    for name, actual in current.items():
        if actual not in {original.get(name), expected.get(name)}:
            raise ValueError('Destination changed outside this task: ' + name)
    marker = root / pipeline.PUBLISHING
    if marker.exists() and (not publication or json.loads(marker.read_text()) != publication):
        raise ValueError('Publication marker belongs to another task or draft')


def interface(work, mid):
    try:
        doc = pipeline.load(module_path(work, mid))
        return {'steps': [{k: s[k] for k in ('id', 'inputs', 'outputs', 'parameters')} for s in doc['steps']],
                'execution': doc['execution'], 'unknowns': doc['unknowns']}
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
        return None


def review_key(work, state, target):
    scope = scope_at(work)
    if target == 'overview':
        content = {'bundle': bundle.hashes(work), 'scope': scope}
    else:
        spec = next(m for m in scope['modules'] if m['id'] == target)
        deps, todo = set(), list(spec['depends_on'])
        by_id = {m['id']: m for m in scope['modules']}
        while todo:
            dep = todo.pop()
            if dep in deps:
                continue
            deps.add(dep)
            todo.extend(by_id[dep]['depends_on'])
        doc = pipeline.load(module_path(work, target))
        refs = [b['source'] for b in doc['execution']['bindings'] if isinstance(b['source'], str)]
        refs += [t['enabled_by'] for t in doc['execution']['tasks'] if isinstance(t.get('enabled_by'), str)]
        locations = pipeline.load(work / 'execution.yaml').get('locations', {})
        content = {'module': digest(module_path(work, target)), 'scope': spec,
                   'shared_sources': scope['shared_sources'],
                   'locations': {r: locations.get(r) for r in refs if r not in doc['execution']['locations']},
                   'dependencies': {d: interface(work, d) for d in sorted(deps)}}
    return bundle.fingerprint({'content': content, 'source': state['inventory_sha256'], 'policy': state['policy_sha256']})


def review_at(root, work, state, target, path, key):
    doc = json.loads(path.read_text())
    errors = record_errors(doc, 'review')
    if errors:
        raise ValueError('Invalid review: ' + json.dumps(errors))
    if doc['scope'] != target or doc['basis_sha256'] != key:
        raise ValueError('Review does not cover the current scope and dependency identity')
    scope = scope_at(work)
    specs = {m['id']: m for m in scope['modules']}
    if target == 'overview':
        required = set(scope['shared_sources']) | {r['path'] for r in scope['coverage'] if r['status'] != 'included'}
        if set(doc['covered_modules']) != specs.keys():
            raise ValueError('Overview review must cover every module and its interfaces')
    else:
        required = set(specs[target]['sources'])
        if doc['covered_modules'] != [target]:
            raise ValueError('Module review must name exactly its module')
    if required - set(doc['covered_sources']):
        raise ValueError('Review omits required source coverage')
    index = json.loads((work / 'index.json').read_text())
    if set(doc['covered_sources']) - index['files'].keys():
        raise ValueError('Review cites unknown source coverage')
    for finding in doc['findings']:
        if finding['target'] not in {'overview', *specs}:
            raise ValueError('Finding targets an unknown module')
        for anchor in finding['evidence']:
            if anchor['path'] not in index['files'] or bundle.anchor_errors(root, anchor):
                raise ValueError('Review finding needs valid native source evidence')
    return doc


def cached_review(root, work, state, target):
    record = state['reviews'].get(target)
    if not record or record['key'] != review_key(work, state, target):
        return None
    path = bundle.local_file(work, record['path'])
    if digest(path) != record['sha256']:
        raise ValueError('An accepted review was modified')
    return review_at(root, work, state, target, path, record['key'])


def task_files(work, allowed):
    excluded = {'state.json', 'host.json', *allowed}
    result = {}
    for path in work.rglob('*'):
        name = str(path.relative_to(work))
        if path.is_symlink():
            raise ValueError('Task drafts/state may not contain symlinks')
        if path.is_file() and name not in excluded and not name.endswith('/protected.json') and not name.endswith('/prompt.md'):
            result[name] = digest(path)
    return result


def check(root, work, *, light=False):
    state = state_at(work)
    unit = (state.get('pending') or {}).get('unit', 'overview')
    action = (state.get('pending') or {}).get('action')
    if not light:
        integrity(root, work, state)
    if action == 'scope' or scope_errors(work):
        gaps = scope_errors(work)
    elif unit != 'overview':
        gaps = module_errors(root, work, unit, light=light)
    else:
        gaps = complete_errors(root, work, light=light)
    return {'gaps': gaps, 'scope': unit, 'runtime_status': 'not_run'}


def finish_round(root, work):
    state = state_at(work)
    pending = state['pending']
    if not pending:
        return state
    folder = work / pending['folder']
    try:
        integrity(root, work, state)
        protected = json.loads((folder / 'protected.json').read_text())
        if task_files(work, pending['allowed']) != protected:
            raise ValueError('Invocation modified files outside its assigned draft/review')
    except (OSError, ValueError) as exc:
        state.update(status='blocked', error=str(exc), pending=None)
        save(work / 'state.json', state)
        return state
    action, unit = pending['action'], pending['unit']
    gaps = []
    try:
        if action == 'review':
            key = review_key(work, state, unit)
            if key != pending['key']:
                raise ValueError('Reviewer changed its contract or dependencies')
            review = review_at(root, work, state, unit, folder / 'review.json', key)
            state['reviews'][unit] = {'key': key, 'path': str((folder / 'review.json').relative_to(work)),
                                      'sha256': digest(folder / 'review.json')}
            for finding in review['findings']:
                if finding['severity'] == 'error':
                    state['repairs'].setdefault(finding['target'], []).append(finding)
        else:
            result = json.loads((folder / 'result.json').read_text())
            problems = record_errors(result, 'result')
            if problems:
                raise ValueError('Invalid writer result: ' + json.dumps(problems))
            for request in result['scope_requests']:
                if any(bundle.anchor_errors(root, a) for a in request['evidence']):
                    raise ValueError('Scope request requires valid source evidence')
            if result['status'] == 'blocked':
                state.update(status='blocked', error=result['summary'])
            elif result['status'] == 'needs_repair':
                requests = result.get('repair_requests', [])
                valid_ids = {'overview', *(m['id'] for m in scope_at(work)['modules'])}
                index = json.loads((work / 'index.json').read_text())
                if not requests:
                    raise ValueError('A repair request must identify a target and source evidence')
                for request in requests:
                    if request['target'] not in valid_ids or request['target'] == unit or request['severity'] != 'error':
                        raise ValueError('Request a blocking repair from a different valid owner; edit your own draft directly')
                    if any(a['path'] not in index['files'] or bundle.anchor_errors(root, a) for a in request['evidence']):
                        raise ValueError('Repair requests require inventoried source evidence')
                for request in requests:
                    state['repairs'].setdefault(request['target'], []).append(request)
            elif result['status'] == 'needs_scope':
                if not result['scope_requests']:
                    raise ValueError('A scope change requires explicit source-backed requests')
                state['scope_requests'] = result['scope_requests']
            elif action == 'scope':
                gaps = scope_errors(work)
                if not gaps:
                    state['scope_requests'] = []
                    valid_ids = {'overview', *(m['id'] for m in scope_at(work)['modules'])}
                    state['repairs'] = {k: v for k, v in state['repairs'].items() if k in valid_ids}
                    state['repairs']['overview'] = [f for f in state['repairs'].get('overview', []) if not scope_finding(f)]
                    invalidate_reviews(work, state, 'overview', scope_only=True)
                    sync_index(work)
            else:
                if unit != 'overview':
                    gaps = module_errors(root, work, unit)
                elif state['repairs'].get('overview'):
                    # A module may need a shared root definition before the other
                    # modules exist. Gate this root edit now; gate the assembled
                    # bundle again after all module drafts are complete.
                    for document in bundle.roots(work):
                        gaps.extend(evidence_errors(root, work, document))
                        if document['validation']['status'] != 'unvalidated':
                            gaps.append({'field': '/validation', 'message': 'Source annotation must remain unvalidated'})
                    gaps.extend(index_errors(work))
                else:
                    gaps = complete_errors(root, work)
                if not gaps:
                    state['repairs'].pop(unit, None)
                    # A completed write always receives fresh review, even when byte-identical.
                    # A reviewer that requested this repair must examine the fix,
                    # even if the target was outside its declared dependency graph.
                    invalidate_reviews(work, state, unit)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
        gaps = [{'field': '/', 'message': str(exc)}]
    save(folder / 'assessment.json', {'gaps': gaps, 'unit': unit, 'action': action})
    state['pending'] = None
    state['last'] = {'action': action, 'unit': unit, 'gaps': gaps}
    if state['status'] not in ('blocked',):
        state['status'] = 'active'
    save(work / 'state.json', state)
    return state


def next_action(root, work, state):
    gaps = scope_errors(work)
    last = state.get('last', {})
    if last.get('action') == 'scope':
        gaps += last.get('gaps', [])
    if gaps or state['scope_requests']:
        return 'scope', 'overview', gaps + state['scope_requests']
    sync_index(work)
    scope = scope_at(work)
    ordered, seen = [], set()
    specs = {m['id']: m for m in scope['modules']}
    def visit(mid):
        if mid in seen:
            return
        seen.add(mid)
        for dep in specs[mid]['depends_on']:
            visit(dep)
        ordered.append(specs[mid])
    for mid in specs:
        visit(mid)
    # Repair targeted findings before reviewing dependents against stale interfaces.
    for mid in [*(m['id'] for m in scope['modules']), 'overview']:
        if state['repairs'].get(mid):
            scoped = [f for f in state['repairs'][mid] if scope_finding(f)]
            if scoped:
                return 'scope', 'overview', scoped
            return 'integrate' if mid == 'overview' else 'write', mid, state['repairs'][mid]
    for spec in ordered:
        mid = spec['id']
        path = module_path(work, mid)
        if not path.exists():
            write_yaml(path, module_template(mid))
        gaps = module_errors(root, work, mid)
        if gaps:
            return 'write', mid, gaps
        previous = state.get('last', {})
        if previous.get('unit') == mid and previous.get('action') == 'write' and previous.get('gaps'):
            return 'write', mid, previous['gaps']
        reviewed = cached_review(root, work, state, mid)
        if reviewed is None:
            return 'review', mid, []
    gaps = complete_errors(root, work)
    if gaps:
        return 'integrate', 'overview', gaps
    previous = state.get('last', {})
    if previous.get('unit') == 'overview' and previous.get('action') == 'integrate' and previous.get('gaps'):
        return 'integrate', 'overview', previous['gaps']
    review = cached_review(root, work, state, 'overview')
    return ('publish', 'overview', []) if review is not None else ('review', 'overview', [])


def publish(root, work, state):
    failures = complete_errors(root, work)
    if failures:
        raise ValueError('Publication requires a valid bundle: ' + json.dumps(failures))
    for target in [*(m['id'] for m in scope_at(work)['modules']), 'overview']:
        review = cached_review(root, work, state, target)
        if review is None or any(f['severity'] == 'error' for f in review['findings']):
            raise ValueError('Publication requires current accepted reviews: ' + target)
    files = bundle.hashes(work)
    if not state['publication']:
        state['publication'] = {'version': 3, 'task': str(work), 'files': files}
        state['published_sha256'] = bundle.fingerprint(files)
        save(work / 'state.json', state)
    if state['publication']['files'] != files:
        raise ValueError('Drafts changed after publication intent was saved')
    integrity(root, work, state)
    marker = root / pipeline.PUBLISHING
    if not marker.exists():
        with tempfile.NamedTemporaryFile(dir=root, prefix='.annotation-', delete=False) as stream:
            tmp = Path(stream.name)
            stream.write((json.dumps(state['publication']) + '\n').encode())
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(tmp, marker)
        finally:
            tmp.unlink(missing_ok=True)
    # Install modules first, then execution, then the scientific index.
    ordered = [*(n for n in files if n not in bundle.ROOTS), 'execution.yaml', 'pipeline.yaml']
    for name in ordered:
        destination = bundle.local_file(root, name, exists=False)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and digest(destination) == files[name]:
            continue
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.annotation-', delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(bundle.local_file(work, name).read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(tmp, destination)
        finally:
            tmp.unlink(missing_ok=True)
    if bundle.hashes(root) != files:
        raise ValueError('Published bundle differs from the accepted draft')
    marker.unlink()
    state.update(status='completed', error=None)
    save(work / 'state.json', state)
    return completed(root, work, state)


def completed(root, work, state):
    return {'status': 'completed', 'version': 3, 'task': str(work), 'rounds': state['rounds'],
            'published': str(root / 'pipeline.yaml'), 'execution': str(root / 'execution.yaml'),
            'documents': list(state['publication']['files']), 'usage': state['usage'],
            'runtime_status': 'not_run', 'validation': 'unvalidated'}


def advance(root, work, *, max_rounds=None, max_attempts=None, max_tools=None, max_seconds=None, session=None):
    state = state_at(work)
    if state['pending']:
        state = finish_round(root, work)
    if max_rounds is not None:
        if type(max_rounds) is not int or max_rounds < max(1, state['rounds']):
            raise ValueError('Round budget cannot be below consumed invocations')
        state['max_rounds'] = max_rounds
    for key, value, consumed in (('max_attempts', max_attempts, max(state['attempts'].values(), default=0)),
                                 ('max_tools', max_tools, state['usage']['tools']),
                                 ('max_seconds', max_seconds, state['usage']['seconds'])):
        if value is not None:
            if type(value) is not int or value < max(1, consumed):
                raise ValueError('Budget cannot be below consumed usage: ' + key)
            state[key] = value
    try:
        integrity(root, work, state)
        if state['status'] == 'completed':
            if bundle.fingerprint(bundle.hashes(root)) != state['published_sha256']:
                raise ValueError('Published bundle changed')
            return completed(root, work, state)
        if state['publication']:
            return publish(root, work, state)
        if state['status'] == 'blocked':
            return {'status': 'blocked', 'task': str(work), 'reason': state['error'], 'rounds': state['rounds']}
        action, unit, gaps = next_action(root, work, state)
        if action == 'publish':
            return publish(root, work, state)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        state.update(status='blocked', error=str(exc))
        save(work / 'state.json', state)
        return {'status': 'blocked', 'task': str(work), 'reason': str(exc), 'rounds': state['rounds']}
    attempt_key = unit + ':' + action
    exhausted = (state['rounds'] >= state['max_rounds'] or state['usage']['tools'] >= state['max_tools']
                 or state['usage']['seconds'] >= state['max_seconds'])
    if exhausted or state['attempts'].get(attempt_key, 0) >= state['max_attempts']:
        state['status'] = 'exhausted' if exhausted else 'stalled'
        save(work / 'state.json', state)
        return {'status': state['status'], 'task': str(work), 'rounds': state['rounds'], 'usage': state['usage'],
                'reason': 'Task budget or local invocation limit reached', 'unit': unit, 'gaps': gaps}
    state['rounds'] += 1
    state['attempts'][attempt_key] = state['attempts'].get(attempt_key, 0) + 1
    folder = work / 'rounds' / f"{state['rounds']:03d}"
    folder.mkdir()
    allowed = [str((folder / ('review.json' if action == 'review' else 'result.json')).relative_to(work))]
    if action == 'scope':
        allowed.append('scope.json')
    elif action == 'integrate':
        allowed.extend(bundle.ROOTS)
    elif action == 'write':
        allowed.append(str(module_path(work, unit).relative_to(work)))
    key = review_key(work, state, unit) if action == 'review' else None
    try:
        scope = scope_at(work) if not scope_errors(work) else None
    except (OSError, ValueError):
        scope = None
    contexts = {}
    if scope and unit != 'overview':
        spec = next(m for m in scope['modules'] if m['id'] == unit)
        contexts = {'module': spec, 'shared_sources': scope['shared_sources'],
                    'dependency_interfaces': {mid: interface(work, mid) for mid in spec['depends_on']}}
    elif scope:
        contexts = {'scope': scope, 'module_interfaces': {m['id']: interface(work, m['id']) for m in scope['modules']}}
    previous = state.get('last', {})
    if action == 'review' and previous.get('action') == 'review' and previous.get('unit') == unit:
        gaps += previous.get('gaps', [])
    handoff = {'version': 3, 'round': state['rounds'], 'next_action': action, 'unit': unit,
               'session_key': ('overview' if unit == 'overview' else 'module:' + unit) + (':review' if action == 'review' else ':write'),
               'basis_sha256': key, 'blocking': gaps, 'allowed_writes': allowed, 'context': contexts,
               'budget': {k: state[k] for k in ('max_rounds', 'max_attempts', 'max_tools', 'max_seconds')},
               'usage': state['usage'], 'source_root': str(root), 'task': str(work)}
    save(folder / 'handoff.json', handoff)
    state.update(status='active', error=None, pending={'action': action, 'unit': unit, 'key': key,
                                                     'folder': str(folder.relative_to(work)), 'allowed': allowed})
    save(work / 'state.json', state)
    save(folder / 'protected.json', task_files(work, allowed))
    return {'status': 'active', 'version': 3, 'task': str(work), 'folder': str(folder), 'handoff': handoff,
            'pipeline_schema': str(bundle.SCHEMA), 'execution_schema': str(bundle.SCHEMA), 'record_schema': str(RECORD_SCHEMA)}


def charge(work, tools=0, seconds=0):
    import math
    if tools < 0 or seconds < 0 or not math.isfinite(seconds):
        raise ValueError('Usage increments must be finite and nonnegative')
    state = state_at(work)
    state['usage']['tools'] += tools
    state['usage']['seconds'] += seconds
    save(work / 'state.json', state)
    return {'usage': state['usage'], 'exhausted': state['usage']['tools'] >= state['max_tools'] or
            state['usage']['seconds'] >= state['max_seconds']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'check', 'advance', 'finish', 'interrupt', 'usage'))
    parser.add_argument('pipeline')
    parser.add_argument('work')
    parser.add_argument('--max-rounds', type=int)
    parser.add_argument('--max-attempts', type=int)
    parser.add_argument('--max-tools', type=int)
    parser.add_argument('--max-seconds', type=int)
    parser.add_argument('--session')
    parser.add_argument('--error')
    parser.add_argument('--light', action='store_true')
    parser.add_argument('--tools', type=int, default=0)
    parser.add_argument('--seconds', type=float, default=0)
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run source inspection and annotation inside Slurm')
    root, work = Path(args.pipeline).resolve(), Path(args.work).resolve()
    if work.is_relative_to(root) or root.is_relative_to(work):
        parser.error('Keep the annotation task and native directory separate')
    if args.action == 'init':
        result = initialize(root, work, 48 if args.max_rounds is None else args.max_rounds,
                            4 if args.max_attempts is None else args.max_attempts,
                            800 if args.max_tools is None else args.max_tools,
                            4500 if args.max_seconds is None else args.max_seconds)
    elif args.action == 'advance':
        result = advance(root, work, max_rounds=args.max_rounds, max_attempts=args.max_attempts,
                         max_tools=args.max_tools, max_seconds=args.max_seconds, session=args.session)
    elif args.action == 'check':
        result = check(root, work, light=args.light)
    elif args.action == 'finish':
        result = finish_round(root, work)
    elif args.action == 'usage':
        result = charge(work, args.tools, args.seconds)
    else:
        result = state_at(work)
        result.update(status='interrupted', error=args.error or 'Model invocation interrupted')
        save(work / 'state.json', result)
    print(json.dumps(result, indent=2))
    if args.action == 'check' and result['gaps']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
