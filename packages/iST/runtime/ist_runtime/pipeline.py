"""Read a native repository's contract without importing or executing its code."""
from pathlib import Path
import json
import hashlib
import subprocess

from .control import sha256

SCHEMA = Path(__file__).resolve().parents[2] / 'skills/ist-analysis/iST/pipeline.schema.json'
EXECUTION_SCHEMA = SCHEMA.with_name('execution.schema.json')
DOCUMENTS = ('pipeline.yaml', 'execution.yaml')
PUBLISHING = '.ist-annotation-publish.json'


def document_hashes(directory):
    from .bundle import hashes
    return hashes(directory)


def contract_hash(directory):
    """One identity covers roots and every explicitly indexed module document."""
    return hashlib.sha256(json.dumps(document_hashes(directory), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def source_lines(root, anchor):
    path = Path(root) / anchor['path']
    if 'cell' in anchor:
        if path.suffix != '.ipynb':
            raise ValueError('Cell anchors require a notebook')
        cell = json.loads(path.read_text())['cells'][anchor['cell']]
        if cell.get('cell_type') != 'code':
            raise ValueError('Notebook evidence must identify a code cell')
        source = cell['source']
        return (''.join(source) if isinstance(source, list) else source).splitlines()
    return path.read_text().splitlines()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate key: {key!r}')
        result[key] = value
    return result


def load(path):
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    def mapping(loader, node):
        loader.flatten_mapping(node)
        return unique_pairs(loader.construct_pairs(node))

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return yaml.load(Path(path).read_text(), Loader=Loader)


def schema_errors(contract, schema=SCHEMA):
    from jsonschema import Draft202012Validator
    validator = Draft202012Validator(json.loads(schema.read_text()))
    return [{'field': '/' + '/'.join(map(str, error.absolute_path)), 'message': error.message}
            for error in sorted(validator.iter_errors(contract), key=lambda e: str(list(e.absolute_path)))]


def reference_errors(contract):
    """Check workflow wiring after shape validation; never infer scientific compatibility."""
    errors = []

    def error(field, message):
        errors.append({'field': field, 'message': message})

    for group in ('steps', 'workflows'):
        seen = set()
        for i, item in enumerate(contract[group]):
            if item['id'] in seen:
                error(f'/{group}/{i}/id', 'Duplicate ID: ' + item['id'])
            seen.add(item['id'])
    steps = {s['id']: s for s in contract['steps']}
    for workflow in contract['workflows']:
        prefix = '/workflows/' + workflow['id']
        produced, seen = {}, set()

        def resolve_binding(binding, field):
            if 'input' in binding:
                if binding['input'] not in workflow['inputs']:
                    error(field, 'Unknown workflow input: ' + binding['input'])
            elif binding['step'] not in produced:
                error(field, 'Producer must be an earlier invocation: ' + binding['step'])
            elif binding['output'] not in produced[binding['step']]:
                error(field, 'Unknown producer output: ' + binding['output'])

        for node in workflow['steps']:
            field = prefix + '/steps/' + node['id']
            if node['id'] in seen:
                error(field + '/id', 'Duplicate invocation ID: ' + node['id'])
            seen.add(node['id'])
            step = steps.get(node['uses'])
            for port, binding in node['inputs'].items():
                resolve_binding(binding, field + '/inputs/' + port)
            if step is None:
                error(field + '/uses', 'Unknown step: ' + node['uses'])
                continue
            for port, artifact in step['inputs'].items():
                if port not in node['inputs'] and not artifact.get('condition'):
                    error(field + '/inputs/' + port, 'Required step input is unbound')
            for port in node['inputs'].keys() - step['inputs'].keys():
                error(field + '/inputs/' + port, 'Unknown step input')
            for param in node.get('parameters', {}).keys() - step['parameters'].keys():
                error(field + '/parameters/' + param, 'Unknown step parameter')
            produced[node['id']] = step['outputs']
        for port, binding in workflow['outputs'].items():
            resolve_binding(binding, prefix + '/outputs/' + port)
    return errors


def execution_errors(contract, execution):
    errors = []

    def error(field, message):
        errors.append({'field': field, 'message': message})

    steps = {s['id']: s for s in contract['steps']}
    workflows = {w['id'] for w in contract['workflows']}
    for group in ('entrypoints', 'tasks'):
        ids = [item['id'] for item in execution[group]]
        if len(ids) != len(set(ids)):
            error('/' + group, 'Duplicate execution IDs')
    entries = {e['id'] for e in execution['entrypoints']}
    covered = set()
    for entry in execution['entrypoints']:
        for workflow in entry['workflows']:
            if workflow not in workflows:
                error('/entrypoints/' + entry['id'] + '/workflows', 'Unknown workflow: ' + workflow)
            covered.add(workflow)
    for workflow in sorted(workflows - covered):
        error('/entrypoints', 'Workflow has no declared entry: ' + workflow)
    tasks = {t['id']: t for t in execution['tasks']}
    covered = set()
    for task in execution['tasks']:
        for step in task['steps']:
            if step not in steps:
                error('/tasks/' + task['id'] + '/steps', 'Unknown scientific step: ' + step)
            covered.add(step)
        for dependency in task.get('depends_on', []):
            if dependency not in tasks or dependency == task['id']:
                error('/tasks/' + task['id'] + '/depends_on', 'Invalid task dependency: ' + dependency)
    pending = {name: set(t.get('depends_on', [])) & tasks.keys() for name, t in tasks.items()}
    while pending:
        ready = {name for name, deps in pending.items() if not deps}
        if not ready:
            error('/tasks', 'Task dependencies contain a cycle')
            break
        pending = {name: deps - ready for name, deps in pending.items() if name not in ready}
    for step in sorted(steps.keys() - covered):
        error('/tasks', 'Scientific step has no execution task: ' + step)
    bound = set()
    for i, binding in enumerate(execution['bindings']):
        prefix = f'/bindings/{i}'
        target = binding['target']
        owner = steps.get(target.get('step'), contract if 'step' not in target else None)
        if owner is None:
            error(prefix + '/target', 'Unknown scientific step')
            continue
        for kind in ('parameter', 'input', 'output'):
            if kind in target and target[kind] not in owner.get(kind + 's', {}):
                error(prefix + '/target', 'Unknown ' + kind + ': ' + target[kind])
        if 'parameter' in target:
            bound.add((target['step'], target['parameter']))
        if 'task' in binding and binding['task'] not in tasks:
            error(prefix + '/task', 'Unknown execution task')
        elif 'task' in binding and 'step' in target and target['step'] not in tasks[binding['task']]['steps']:
            error(prefix + '/task', 'Task does not execute the target step')
    for step in contract['steps']:
        for name in step['parameters']:
            if (step['id'], name) not in bound:
                error('/bindings', f"Parameter has no source binding: {step['id']}.{name}")
    integration = execution.get('integration')
    if integration and integration['entrypoint'] not in entries:
        error('/integration/entrypoint', 'Unknown entrypoint')
    return errors


def bundle_errors(directory):
    """Closed document schemas first, then cross-document relationships."""
    contract, execution = (load(Path(directory) / name) for name in DOCUMENTS)
    if isinstance(contract, dict) and contract.get('version') == 3:
        from .bundle import errors
        return errors(directory)
    errors = []
    for name, value, schema in zip(DOCUMENTS, (contract, execution), (SCHEMA, EXECUTION_SCHEMA)):
        errors += [{**e, 'field': '/' + name + e['field']} for e in schema_errors(value, schema)]
    if not errors:
        errors += [{**e, 'field': '/pipeline.yaml' + e['field']} for e in reference_errors(contract)]
        errors += [{**e, 'field': '/execution.yaml' + e['field']} for e in execution_errors(contract, execution)]
    return errors


def inspect(path, *, source_root=None, module=None, step=None, workflow=None, task=None):
    path = Path(path).expanduser().resolve()
    contract_path = path / 'pipeline.yaml' if path.is_dir() else path
    if contract_path.name != 'pipeline.yaml':
        raise ValueError('Place the contract at the native repository root as pipeline.yaml')
    # Annotation drafts live in the session directory until acceptance. Resolve
    # their code references against the native source, not the draft directory.
    root = Path(source_root).resolve() if source_root is not None else contract_path.parent
    if source_root is None and (root / PUBLISHING).exists():
        raise ValueError('Contract publication is incomplete; resume its annotation task before inspection')
    contract = load(contract_path)
    if isinstance(contract, dict) and contract.get('version') == 3:
        from .bundle import inspect as inspect_bundle
        return inspect_bundle(contract_path.parent, source_root=source_root,
                              module=module, step=step, workflow=workflow, task=task)
    if any(v is not None for v in (module, step, workflow, task)):
        raise ValueError('Selective inspection requires a v3 contract')
    if not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] not in (1, 2):
        raise ValueError('pipeline.yaml requires version: 1 (legacy) or 2')
    if contract['version'] == 2:
        errors = bundle_errors(contract_path.parent)
        if errors:
            raise ValueError('pipeline schema: ' + '; '.join(e['field'] + ': ' + e['message'] for e in errors))
    execution = load(contract_path.with_name('execution.yaml')) if contract['version'] == 2 else None

    def mapping(value, label):
        if not isinstance(value, dict) or not value:
            raise ValueError(label + ' must be a nonempty mapping')
        return value

    def text(value, label):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(label + ' must be a nonempty string')
        return value

    def sequence(value, label, *, nonempty=False):
        if not isinstance(value, list) or (nonempty and not value):
            raise ValueError(label + ' must be a list' + (' with at least one item' if nonempty else ''))
        return value

    text(contract.get('name'), 'name')
    for assay in sequence(contract.get('assays'), 'assays', nonempty=True):
        text(assay, 'assay')
    source = mapping(contract.get('source'), 'source')
    for key in ('repository', 'revision'):
        if key not in source or (source[key] is not None and not isinstance(source[key], str)):
            raise ValueError('source.' + key + ' must be a string or null')
    authorship = mapping(contract.get('authorship'), 'authorship')
    if authorship.get('kind') not in ('human', 'builder', 'mixed'):
        raise ValueError('authorship.kind must be human, builder or mixed')
    for author in sequence(authorship.get('authors'), 'authorship.authors', nonempty=True):
        text(author, 'author')
    for publication in sequence(contract.get('publications'), 'publications'):
        text(publication, 'publication URL or citation')
    for group in ('inputs', 'outputs'):
        for name, description in mapping(contract.get(group), group).items():
            mapping(description, group + '.' + name)
            for field in ('format', 'description'):
                text(description.get(field), group + '.' + name + '.' + field)
    mapping(contract.get('environment'), 'environment')

    files = {}

    def code_file(value):
        text(value, 'code path')
        file = (root / value).resolve()
        if Path(value).is_absolute() or not file.is_relative_to(root) or not file.is_file():
            raise ValueError('Code reference must be an existing file inside the native repository: ' + value)
        files[value] = sha256(file)

    entrypoint_ids = set()
    for group in ('steps', 'entrypoints'):
        ids = set()
        owner = execution if group == 'entrypoints' and execution else contract
        for item in sequence(owner.get(group), group, nonempty=True):
            mapping(item, group + ' item')
            identifier = text(item.get('id'), group + '.id')
            if identifier in ids:
                raise ValueError('Duplicate ' + group + ' id: ' + identifier)
            ids.add(identifier)
            if group == 'steps':
                for algorithm in sequence(item.get('algorithms'), 'algorithms', nonempty=True):
                    text(algorithm, 'algorithm')
                for code in sequence(item.get('code'), 'code', nonempty=True):
                    code_file(code)
                if not isinstance(item.get('parameters'), dict):
                    raise ValueError('Step parameters must be a mapping (empty if configured elsewhere)')
            else:
                entrypoint_ids.add(identifier)
                code_file(item.get('path'))
                text(item.get('invocation'), 'entrypoint invocation')
                if execution is None and item.get('execution') not in ('synchronous', 'slurm_graph', 'manual'):
                    raise ValueError('Entrypoint execution must be synchronous, slurm_graph or manual')

    if execution:
        for task in execution['tasks']:
            for path in task['code']:
                code_file(path)
            if 'enabled_by' in task:
                code_file(task['enabled_by']['file'])
        for binding in execution['bindings']:
            code_file(binding['source']['file'])
            if binding['source']['kind'] == 'notebook':
                source_lines(root, {'path': binding['source']['file'], 'cell': binding['source']['cell']})

    integration = (execution or contract).get('integration')
    if integration is not None:
        mapping(integration, 'integration')
        if integration.get('tier') not in ('native', 'launch', 'connect'):
            raise ValueError('integration.tier must be native, launch or connect')
        if integration.get('entrypoint') not in entrypoint_ids:
            raise ValueError('integration.entrypoint must name a declared entrypoint')
        for gap in sequence(integration.get('gaps'), 'integration.gaps'):
            text(gap, 'integration gap')

    for item in sequence(contract.get('history'), 'history', nonempty=True):
        mapping(item, 'history item')
        for field in ('date', 'actor', 'action', 'description'):
            text(item.get(field), 'history.' + field)
        if item.get('code_revision') is not None:
            text(item['code_revision'], 'history.code_revision')
        sequence(item.get('evidence'), 'history.evidence')
    validation = mapping(contract.get('validation'), 'validation')
    if validation.get('status') not in ('unvalidated', 'validated'):
        raise ValueError('validation.status must be unvalidated or validated')
    text(validation.get('scope'), 'validation.scope')
    sequence(validation.get('evidence'), 'validation.evidence', nonempty=validation['status'] == 'validated')

    warnings = []
    if integration is None:
        warnings.append('Integration tier is undeclared; inspect execution readiness before processing')
    elif integration['tier'] == 'connect':
        warnings.append('Reusable connections are incomplete; route integration work to building')
    revision = None
    changed = []
    if (root / '.git').exists():
        head = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'],
                              capture_output=True, text=True, timeout=10)
        revision = head.stdout.strip() if head.returncode == 0 else None
        if revision is None:
            warnings.append('Git repository has no readable HEAD; record a revision before releasing')
        changed = subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=normal'],
                                          text=True, timeout=10).splitlines()
        if revision != source['revision']:
            warnings.append('Current Git HEAD differs from source.revision; describe local changes in history')
        if changed:
            warnings.append('Working tree has changes; source.revision alone does not identify this pipeline')
    else:
        warnings.append('No Git metadata; source.revision is declared provenance, not a verified checkout')
    warnings.append('Validation and history are declarations; inspection does not establish their scientific validity')
    return {'pipeline_directory': str(root), 'contract_path': str(contract_path),
            'contract_sha256': contract_hash(contract_path.parent) if execution else sha256(contract_path), 'contract': contract,
            **({'execution_contract': execution, 'document_sha256': document_hashes(contract_path.parent)} if execution else {}),
            'code': {'git_head': revision, 'working_tree_changes': changed, 'referenced_files_sha256': files},
            'warnings': warnings, 'execution_supported': False,
            'scope': 'Contract and referenced-file inspection only; no native code was imported or executed'}
