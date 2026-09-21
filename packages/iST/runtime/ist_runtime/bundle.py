"""Modular native contracts: explicit membership, deterministic assembly and views.

No source imports, scheduler assumptions or repository-specific inference.
"""
import copy
import hashlib
import json
from pathlib import Path
import yaml

from . import pipeline

SCHEMA = pipeline.SCHEMA.with_name('bundle.schema.json')
ROOTS = ('pipeline.yaml', 'execution.yaml')


def local_file(root, name, *, exists=True):
    """Reject escaping paths and symlink components, including contract directories."""
    path = Path(name)
    if path.is_absolute() or not path.parts or '..' in path.parts or str(path) != name:
        raise ValueError('Expected a normalized relative file: ' + str(name))
    result = Path(root) / path
    if any(p.is_symlink() for p in [result, *list(result.parents)[:len(path.parts) - 1]]):
        raise ValueError('Symlink contract/source path: ' + name)
    if not result.resolve().is_relative_to(Path(root).resolve()) or (exists and not result.is_file()):
        raise ValueError('Missing or escaping file: ' + name)
    return result


def members(root):
    """Read only the root index. Never glob a native contracts/ directory."""
    root = Path(root)
    names = list(ROOTS)
    if (root / 'pipeline.yaml').exists():
        document = pipeline.load(local_file(root, 'pipeline.yaml'))
        if isinstance(document, dict) and document.get('version') == 3:
            seen = set()
            for item in document.get('modules', []):
                name = item['path']
                import re
                if not re.fullmatch(r'contracts/[A-Za-z0-9_-]+\.yaml', name) or name in seen:
                    raise ValueError('Invalid or duplicate module path: ' + str(name))
                local_file(root, name, exists=False)
                seen.add(name)
                names.append(name)
    return names


def hashes(root, names=None):
    return {name: pipeline.sha256(local_file(root, name)) if (Path(root) / name).exists() else None
            for name in sorted(names if names is not None else members(root))}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def schema_errors(document, kind):
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    schemas = [json.loads(p.read_text()) for p in (SCHEMA, pipeline.SCHEMA, pipeline.EXECUTION_SCHEMA)]
    registry = Registry().with_resources([
        ('https://ist.local/' + path.name, Resource.from_contents(schema))
        for path, schema in zip((SCHEMA, pipeline.SCHEMA, pipeline.EXECUTION_SCHEMA), schemas)])
    schema = {**schemas[0], '$ref': '#/$defs/' + kind}
    return [{'field': '/' + '/'.join(map(str, e.absolute_path)), 'message': e.message}
            for e in sorted(Draft202012Validator(schema, registry=registry).iter_errors(document),
                            key=lambda e: str(list(e.absolute_path)))]


def roots(root):
    result = [pipeline.load(local_file(root, name)) for name in ROOTS]
    for name, document, kind in zip(ROOTS, result, ('pipeline', 'execution')):
        errors = schema_errors(document, kind)
        if errors:
            raise ValueError(name + ': ' + '; '.join(e['field'] + ': ' + e['message'] for e in errors))
    return result


def index_owners(science):
    owners = {kind: {} for kind in ('steps', 'tasks')}
    ids, paths = set(), set()
    for module in science['modules']:
        if module['id'] in ids or module['path'] in paths:
            raise ValueError('Duplicate module ID or path')
        ids.add(module['id'])
        paths.add(module['path'])
        for kind in owners:
            for name in module[kind]:
                if name in owners[kind]:
                    raise ValueError('Duplicate indexed ' + kind + ': ' + name)
                owners[kind][name] = module['id']
    for module in science['modules']:
        if set(module['depends_on']) - ids or module['id'] in module['depends_on']:
            raise ValueError('Invalid module dependency: ' + module['id'])
    registry = {m['id']: m for m in science['modules']}
    visiting, visited = set(), set()
    def visit(mid):
        if mid in visiting:
            raise ValueError('Cyclic module dependencies: ' + mid)
        if mid in visited:
            return
        visiting.add(mid)
        for dep in registry[mid]['depends_on']:
            visit(dep)
        visiting.remove(mid)
        visited.add(mid)
    for mid in registry:
        visit(mid)
    for name in (s['id'] for s in science['steps']):
        if name in owners['steps']:
            raise ValueError('Inline step duplicates module export: ' + name)
    return owners


def read(root, *, module=None, step=None, workflow=None, task=None):
    """Only open modules needed by a selector, its execution and dependencies."""
    if sum(v is not None for v in (module, step, workflow, task)) > 1:
        raise ValueError('Use one module, step, workflow or task selector')
    science, execution = roots(root)
    owners = index_owners(science)
    registry = {m['id']: m for m in science['modules']}
    selected = any(v is not None for v in (module, step, workflow, task))
    needed, steps, tasks = set(), set(), set()
    if not selected:
        needed.update(registry)
    elif module is not None:
        if module not in registry:
            raise ValueError('Unknown module: ' + module)
        needed.add(module)
    elif step is not None:
        steps.add(step)
    elif task is not None:
        tasks.add(task)
    else:
        flows = [w for w in science['workflows'] if w['id'] == workflow]
        if not flows:
            raise ValueError('Unknown workflow: ' + workflow)
        steps.update(n['uses'] for w in flows for n in w['steps'])
    loaded, all_steps, all_tasks = {}, {s['id'] for s in science['steps']}, {t['id'] for t in execution['tasks']}
    if all_tasks & owners['tasks'].keys():
        raise ValueError('Inline task duplicates module export')
    while True:
        # A selected task can live in the root document and call modular science.
        old_tasks = None
        while old_tasks != tasks:
            old_tasks = tasks.copy()
            for item in execution['tasks']:
                if not selected or item['id'] in tasks:
                    steps.update(item['steps'])
                    tasks.update(item.get('depends_on', []))
        for names, kind, inline in ((steps, 'steps', all_steps), (tasks, 'tasks', all_tasks)):
            for name in names:
                if name in owners[kind]:
                    needed.add(owners[kind][name])
                elif name not in inline:
                    raise ValueError('Unknown ' + kind + ': ' + name)
        for mid in list(needed):
            needed.update(registry[mid]['depends_on'])
        pending = needed - loaded.keys()
        if not pending:
            break
        for mid in sorted(pending):
            spec = registry[mid]
            doc = pipeline.load(local_file(root, spec['path']))
            errors = schema_errors(doc, 'module')
            if errors:
                raise ValueError(spec['path'] + ': ' + '; '.join(e['field'] + ': ' + e['message'] for e in errors))
            if doc['id'] != mid or [s['id'] for s in doc['steps']] != spec['steps'] or [t['id'] for t in doc['execution']['tasks']] != spec['tasks']:
                raise ValueError('Module export index differs: ' + mid)
            loaded[mid] = doc
            # Loaded tasks can span scientific modules; follow those references too.
            for item in doc['execution']['tasks']:
                steps.update(item['steps'])
                tasks.update(item.get('depends_on', []))
    combined, native = copy.deepcopy(science), copy.deepcopy(execution)
    for spec in science['modules']:
        if spec['id'] not in loaded:
            continue
        doc = loaded[spec['id']]
        combined['steps'].extend(doc['steps'])
        native['tasks'].extend(doc['execution']['tasks'])
        native['bindings'].extend(doc['execution']['bindings'])
        for name, location in doc['execution']['locations'].items():
            if name in native['locations']:
                raise ValueError('Duplicate location definition: ' + name)
            native['locations'][name] = location
    for item in native['bindings']:
        if isinstance(item['source'], str):
            if item['source'] not in native['locations']:
                raise ValueError('Unknown source location: ' + item['source'])
            item['source'] = native['locations'][item['source']]
    for item in native['tasks']:
        if isinstance(item.get('enabled_by'), str):
            if item['enabled_by'] not in native['locations']:
                raise ValueError('Unknown switch location: ' + item['enabled_by'])
            item['enabled_by'] = native['locations'][item['enabled_by']]
    if selected:
        available = {s['id'] for s in combined['steps']}
        combined['workflows'] = [w for w in combined['workflows'] if
            (workflow is None or w['id'] == workflow) and all(n['uses'] in available for n in w['steps'])]
        native['tasks'] = [t for t in native['tasks'] if set(t['steps']) <= available]
        task_ids = {t['id'] for t in native['tasks']}
        native['bindings'] = [b for b in native['bindings'] if
            ('step' not in b['target'] or b['target']['step'] in available) and ('task' not in b or b['task'] in task_ids)]
        flow_ids = {w['id'] for w in combined['workflows']}
        native['entrypoints'] = [{**e, 'workflows': [w for w in e['workflows'] if w in flow_ids]}
                                 for e in native['entrypoints'] if set(e['workflows']) & flow_ids]
        if native.get('integration', {}).get('entrypoint') not in {e['id'] for e in native['entrypoints']}:
            native.pop('integration', None)
    files = [*ROOTS, *(registry[mid]['path'] for mid in loaded)]
    return {'contract': combined, 'execution_contract': native, 'modules': loaded,
            'documents': sorted(files), 'selection': {'module': module, 'step': step, 'workflow': workflow, 'task': task},
            'complete_bundle': not selected}


def anchor_errors(root, anchor):
    try:
        local_file(root, anchor['path'])
        lines = pipeline.source_lines(root, anchor)
        a, b = anchor['lines']
        if type(a) is not int or type(b) is not int or not 1 <= a <= b <= len(lines):
            raise ValueError('Line range is outside source')
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return [str(exc)]
    return []


def walk_anchors(value):
    if isinstance(value, dict):
        if 'path' in value and 'lines' in value:
            yield value
        for child in value.values():
            yield from walk_anchors(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_anchors(child)


def errors(root, *, source_root=None, view=None):
    """Validate explicit relationships. Free-text scientific meanings need review."""
    try:
        view = view or read(root)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        return [{'field': '/', 'message': str(exc)}]
    science, execution = view['contract'], view['execution_contract']
    result = pipeline.reference_errors(science)
    def gap(field, message):
        result.append({'field': field, 'message': message})
    steps = {s['id']: s for s in science['steps']}
    if not steps:
        gap('/steps', 'Describe at least one scientific step')
    tasks = {t['id']: t for t in execution['tasks']}
    if len(tasks) != len(execution['tasks']):
        gap('/execution/tasks', 'Duplicate task ID')
    entries = {e['id'] for e in execution['entrypoints']}
    if len(entries) != len(execution['entrypoints']):
        gap('/execution/entrypoints', 'Duplicate entrypoint ID')
    flows = {w['id'] for w in science['workflows']}
    for entry in execution['entrypoints']:
        if set(entry['workflows']) - flows:
            gap('/execution/entrypoints/' + entry['id'], 'Unknown workflow reference')
    bound = set()
    for i, binding in enumerate(execution['bindings']):
        target = binding['target']
        sid = target.get('step')
        owner = steps.get(sid) if sid else science
        field = '/execution/bindings/' + str(i)
        if owner is None:
            gap(field, 'Unknown scientific step: ' + str(sid))
        else:
            for key, group in (('parameter', 'parameters'), ('input', 'inputs'), ('output', 'outputs')):
                if key in target and target[key] not in owner.get(group, {}):
                    gap(field, 'Unknown ' + key + ': ' + target[key])
            if 'parameter' in target:
                bound.add((sid, target['parameter']))
        if 'task' in binding and binding['task'] not in tasks:
            gap(field, 'Unknown task reference')
        elif 'task' in binding and sid and sid not in tasks[binding['task']]['steps']:
            gap(field, 'Task does not execute the target step')
    for sid, step_doc in steps.items():
        for name in step_doc['parameters']:
            if (sid, name) not in bound:
                gap('/steps/' + sid + '/parameters/' + name, 'Parameter has no source binding')
    visiting, visited = set(), set()
    def visit(name):
        if name in visiting:
            gap('/execution/tasks/' + name, 'Cyclic task dependencies')
            return
        if name in visited:
            return
        visiting.add(name)
        for dep in tasks[name].get('depends_on', []):
            if dep not in tasks:
                gap('/execution/tasks/' + name, 'Unknown dependency: ' + dep)
            else:
                visit(dep)
        visiting.remove(name)
        visited.add(name)
    for name, item in tasks.items():
        if set(item['steps']) - steps.keys():
            gap('/execution/tasks/' + name, 'Unknown scientific step')
        visit(name)
    if execution.get('integration', {}).get('entrypoint') not in entries and 'integration' in execution:
        gap('/execution/integration', 'Unknown integration entrypoint')
    # Check explicitly declared handoff fields, with no inferred units/conversions.
    for flow in science['workflows']:
        outputs = {}
        for node in flow['steps']:
            target = steps.get(node['uses'])
            if target is None:
                continue
            for port, ref in node['inputs'].items():
                actual = flow['inputs'].get(ref.get('input')) if 'input' in ref else outputs.get(ref.get('step'), {}).get(ref.get('output'))
                expected = target['inputs'].get(port)
                if actual and expected:
                    for key in ('format', 'axes', 'units', 'coordinates'):
                        if key in actual and key in expected and actual[key].strip().casefold() != expected[key].strip().casefold():
                            gap('/workflows/' + flow['id'] + '/' + node['id'] + '/' + port,
                                'Declared interface differs in ' + key + '; explain a conversion as a step or correct the declarations')
            outputs[node['id']] = target['outputs']
    if source_root is not None:
        native = Path(source_root)
        for document in (science, execution, *view['modules'].values()):
            for anchor in walk_anchors(document):
                for error in anchor_errors(native, anchor):
                    gap('/evidence/' + str(anchor.get('path')), error)
        for location in [*execution['locations'].values(), *(b['source'] for b in execution['bindings']),
                         *(t['enabled_by'] for t in tasks.values() if 'enabled_by' in t)]:
            for error in anchor_errors(native, {'path': location['file'], 'lines': location['lines'],
                                                **({'cell': location['cell']} if 'cell' in location else {})}):
                gap('/execution/locations', error)
        paths = {p for s in steps.values() for p in s['code']} | {p for t in tasks.values() for p in t['code']} | {e['path'] for e in execution['entrypoints']}
        for path in paths:
            try:
                local_file(native, path)
            except ValueError as exc:
                gap('/code/' + path, str(exc))
    return result


def inspect(root, *, source_root=None, **selection):
    root = Path(root)
    native = Path(source_root) if source_root is not None else root
    if source_root is None and (root / pipeline.PUBLISHING).exists():
        raise ValueError('Contract publication is incomplete; resume its annotation task')
    view = read(root, **selection)
    failures = errors(root, source_root=native, view=view)
    if failures:
        raise ValueError('; '.join(e['field'] + ': ' + e['message'] for e in failures))
    documents = hashes(root, view['documents'])
    paths = {p for s in view['contract']['steps'] for p in s['code']} | {p for t in view['execution_contract']['tasks'] for p in t['code']}
    return {**view, 'pipeline_directory': str(native), 'contract_path': str(root / 'pipeline.yaml'),
            'document_sha256': documents, 'contract_sha256': fingerprint(documents),
            'code': {'referenced_files_sha256': {p: pipeline.sha256(local_file(native, p)) for p in sorted(paths)}},
            'execution_supported': False,
            'warnings': ['Source contracts and reviews do not establish runtime or scientific validity'],
            'scope': 'Full contract bundle' if view['complete_bundle'] else 'Selected dependency closure only; unrelated modules were not read or validated'}
