"""Static inventory and acceptance for source annotation; never execute native code.

The model supplies scientific descriptions. This helper checks independently
extractable facts and returns gaps; it does not certify those descriptions.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import yaml

from ist_runtime import pipeline
import source_inventory
from source_inventory import inventory, sources, revision, native_errors

RECORD_SCHEMA = Path(__file__).resolve().parents[1] / 'references/annotation.schema.json'
PROMPTS = Path(__file__).resolve().parents[3] / 'annotation-prompts.mts'


def record_errors(value, kind):
    from jsonschema import Draft202012Validator
    schema = json.loads(RECORD_SCHEMA.read_text())
    schema['$ref'] = '#/$defs/' + kind
    return [{'field': '/' + '/'.join(map(str, e.absolute_path)), 'message': e.message}
            for e in sorted(Draft202012Validator(schema).iter_errors(value), key=lambda e: str(list(e.absolute_path)))]


def save(path, value, kind=None):
    if kind and (errors := record_errors(value, kind)):
        raise ValueError(f'Invalid {kind}: {errors}')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write((json.dumps(value, indent=2) + '\n').encode())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def policy_digest():
    return hashlib.sha256(b''.join(p.read_bytes() for p in (
        pipeline.SCHEMA, pipeline.EXECUTION_SCHEMA, pipeline.SCHEMA.with_name('pipeline-contract.md'), RECORD_SCHEMA,
        Path(source_inventory.__file__), Path(source_inventory.__file__).with_name('inspect_autostarfinder.py'),
        Path(__file__), Path(pipeline.__file__), PROMPTS, PROMPTS.with_name('annotation.mts'),
        RECORD_SCHEMA.with_name('annotate.md')))).hexdigest()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scaffold(index, name):
    """Generate structure, not scientific claims or inferred file flow."""
    native = index['native']
    candidates = native['stages'] if native else [{'id': 'step_1', 'wrapper':
        index['candidates'][0]['path'] if index['candidates'] else 'TODO: locate implementation'}]
    artifact = {'format': 'TODO: inspect format', 'description': 'TODO: inspect contents and constraints'}
    validation = {'status': 'unvalidated', 'scope': 'Source annotation only; no native execution', 'evidence': []}
    contract = {
        'version': 2, 'name': name, 'assays': ['TODO: inspect assay support'],
        'source': {'repository': None, 'revision': index['revision']},
        'authorship': {'kind': 'human', 'authors': ['TODO: inspect source attribution']},
        'publications': [], 'inputs': {'input': artifact}, 'outputs': {'output': artifact},
        'environment': {'requirements': ['TODO: inspect dependencies']},
        'steps': [{'id': s['id'], 'algorithms': ['TODO: follow the called implementation'],
                   'code': [s['wrapper']], 'parameters': {}, 'inputs': {'input': artifact},
                   'outputs': {'output': artifact}, 'checks': [], 'evidence': [], 'unknowns': []}
                  for s in candidates],
        'workflows': [{'id': 'workflow_1', 'description': 'TODO: trace actual file flow and alternatives',
                       'inputs': {'input': artifact},
                       'steps': [{'id': 'node_1', 'uses': candidates[0]['id'], 'inputs': {'input': {'input': 'input'}}}],
                       'outputs': {'output': {'step': 'node_1', 'output': 'output'}}, 'evidence': []}],
        'execution': 'execution.yaml', 'history': [], 'validation': validation,
    }
    execution = {
        'version': 1, 'pipeline': 'pipeline.yaml', 'backend': 'slurm' if native else 'local', 'origin': 'native',
        'entrypoints': [{'id': 'generate' if native else 'entry_1',
                         'path': native['generator'] if native else candidates[0]['wrapper'], 'kind': 'cli',
                         'invocation': 'TODO: inspect native entry and working directory', 'workflows': ['workflow_1']}],
        'bindings': [],
        'tasks': [{'id': s['id'], 'steps': [s['id']], 'code': [s['wrapper']],
                   'scope': 'TODO: inspect sample/FOV/round scope', 'mapping': 'TODO: map native task to scientific steps',
                   'completion': ['TODO: inspect completion signals'],
                   **({'enabled_by': {'kind': 'config', 'file': native['config'], 'section': 'DEFAULT', 'key': s['run_key']}}
                      if native else {})} for s in candidates],
        'lifecycle': {key: 'TODO: inspect native behavior or state unsupported' for key in
                      ('submit', 'discover', 'status', 'completion', 'resume', 'cancel')},
        'evidence': [], 'unknowns': [], 'validation': validation,
    }
    if native:
        execution['slurm'] = {key: 'TODO: inspect native behavior' for key in ('job_ids', 'arrays', 'dependencies')}
    return dict(zip(pipeline.DOCUMENTS, (contract, execution)))


def snapshot(work, folder):
    for name in pipeline.DOCUMENTS:
        (folder / name).write_bytes((work / name).read_bytes())


def initialize(root, work, max_rounds=12):
    if type(max_rounds) is not int or max_rounds < 1:
        raise ValueError('Round budget must be a positive integer')
    index = inventory(root)
    if (root / pipeline.PUBLISHING).exists():
        raise ValueError('Incomplete publication; resume its existing annotation task')
    work.mkdir()  # A new attempt never overwrites another attempt's evidence.
    index['original_contracts'] = pipeline.document_hashes(root)
    (work / 'index.json').write_text(json.dumps(index, indent=2) + '\n')
    for name, template in scaffold(index, root.name).items():
        existing = root / name
        if existing.exists():
            (work / name.replace('.yaml', '.before.yaml')).write_bytes(existing.read_bytes())
            (work / name).write_bytes(existing.read_bytes())
        else:
            (work / name).write_text(yaml.safe_dump(template, sort_keys=False))
    (work / 'rounds').mkdir()
    save(work / 'state.json', {
        'version': 1, 'pipeline': str(root), 'inventory_sha256': digest(work / 'index.json'),
        'policy_sha256': policy_digest(), 'rounds': 0, 'max_rounds': max_rounds,
        'status': 'active', 'pending': None, 'basis': None, 'last_blockers': [], 'stalled_rounds': 0,
        'publication': None, 'published_sha256': None, 'error': None}, 'state')
    return {'native_tasks': [s['id'] for s in (index['native'] or {}).get('stages', [])],
            'source_files': len(index['files']), 'candidates': len(index['candidates'])}


def placeholders(value):
    if isinstance(value, str):
        return value.strip().startswith('TODO:')
    if isinstance(value, dict):
        return any(placeholders(v) for v in value.values())
    if isinstance(value, list):
        return any(placeholders(v) for v in value)
    return False


def check_draft(work):
    """Cheap edit feedback: shape and references only, no source hashing or review."""
    try:
        return {'gaps': pipeline.bundle_errors(work), 'scope': 'Document schemas and cross-references only'}
    except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
        return {'gaps': [{'field': '/', 'message': str(exc)}], 'scope': 'Document schemas and cross-references only'}


def assess(root, work, *, publication=None):
    index = json.loads((work / 'index.json').read_text())
    gaps = []

    def gap(code, message, step=None, field='/'):
        gaps.append({'code': code, 'step': step, 'field': field, 'message': message})

    unchanged = sources(root) == index['files'] and revision(root) == index['revision']
    if not unchanged:
        gap('source_changed', 'Native source changed during annotation; do not repair source to satisfy the contract')
    for name, current in pipeline.document_hashes(root).items():
        allowed = {index['original_contracts'][name]}
        if publication:
            allowed.add(publication[name])
        if current not in allowed:
            gap('destination_changed', 'Native contract changed outside this staged attempt', field='/' + name)
    marker = root / pipeline.PUBLISHING
    if marker.exists():
        try:
            if not publication or json.loads(marker.read_text()) != publication_marker(work):
                raise ValueError('Publication belongs to another attempt or different draft')
        except (ValueError, OSError) as exc:
            gap('destination_changed', str(exc), field='/' + pipeline.PUBLISHING)
    result = {'schema_ok': False, 'coverage_ok': False, 'evidence_ok': False,
              'source_unchanged': unchanged, 'gaps': gaps, 'runtime_status': 'not_run',
              'scope': 'Static structure, native inventory and source anchors; semantic accuracy needs source review'}
    try:
        draft, execution = (pipeline.load(work / name) for name in pipeline.DOCUMENTS)
        for name, value, schema in zip(pipeline.DOCUMENTS, (draft, execution), (pipeline.SCHEMA, pipeline.EXECUTION_SCHEMA)):
            for error in pipeline.schema_errors(value, schema):
                gap('schema', error['message'], field='/' + name + error['field'])
        if any(g['code'] == 'schema' for g in gaps):
            return result
        result['schema_ok'] = True
        for code, name, errors in (
            ('workflow_reference', 'pipeline.yaml', pipeline.reference_errors(draft)),
            ('execution_reference', 'execution.yaml', pipeline.execution_errors(draft, execution)),
        ):
            for error in errors:
                gap(code, error['message'], field='/' + name + error['field'])
        if not any(g['code'].endswith('_reference') for g in gaps):
            pipeline.inspect(work / 'pipeline.yaml', source_root=root)
    except (OSError, ValueError, TypeError, KeyError, IndexError, yaml.YAMLError) as exc:
        gap('schema', str(exc))
        result['schema_ok'] = False
        return result
    result['contract_sha256'] = pipeline.contract_hash(work)
    if placeholders(draft) or placeholders(execution):
        gap('placeholder', 'Fill remaining TODO values from source; record genuine unknowns explicitly')
    if draft['source']['revision'] != index['revision']:
        gap('revision', 'source.revision differs from the inventoried checkout', field='/source/revision')
    for name, value in zip(pipeline.DOCUMENTS, (draft, execution)):
        if value['validation']['status'] != 'unvalidated':
            gap('validation_scope', 'Source annotation alone must remain unvalidated', field='/' + name + '/validation/status')
    # Accepted tasks are disposable; final provenance must not depend on their logs.
    citations = [('/' + name + '/validation/evidence', value['validation']['evidence'])
                 for name, value in zip(pipeline.DOCUMENTS, (draft, execution))]
    citations += [(f'/pipeline.yaml/history/{i}/evidence', item['evidence']) for i, item in enumerate(draft['history'])]
    for field, values in citations:
        for i, value in enumerate(values):
            relative_trace = value.startswith(('rounds/', 'annotation/')) and value not in index['files']
            if relative_trace or any(marker in value for marker in (str(work), '.ist/tasks/', '.ist/sessions/')):
                gap('temporary_evidence', 'Cite retained native sources; annotation intermediates are removed after acceptance',
                    field=field + '/' + str(i))
    if (work / 'pipeline.before.yaml').exists():
        before = yaml.safe_load((work / 'pipeline.before.yaml').read_text())
        if isinstance(before, dict):
            for field in ('authorship', 'publications'):
                if field in before and draft.get(field) != before[field]:
                    gap('provenance', 'Preserve existing ' + field + '; record corrections separately in history', field='/' + field)
            for item in before.get('history', []):
                if item not in draft['history']:
                    gap('history', 'An existing history entry was removed or rewritten', field='/history')
    gaps.extend(native_errors(index, execution))
    evidence_gaps = 0
    items = [(group, item) for group in ('steps', 'workflows') for item in draft[group]] + [('execution', execution)]
    for group, item in items:
        sid = item['id'] if group == 'steps' else None
        prefix = '/execution.yaml' if group == 'execution' else '/pipeline.yaml/' + group + '/' + item['id']
        anchors = item['evidence']
        supported = set()
        if not isinstance(anchors, list):
            anchors = []
        for number, anchor in enumerate(anchors):
            try:
                path, span, fields = anchor['path'], anchor['lines'], anchor['supports']
                if path not in index['files'] or len(span) != 2 or any(type(n) is not int for n in span):
                    raise ValueError()
                lines = pipeline.source_lines(root, anchor)
                if not 1 <= span[0] <= span[1] <= len(lines) or not isinstance(fields, list):
                    raise ValueError()
                supported.update(fields)
            except (KeyError, IndexError, TypeError, ValueError, OSError):
                gap('source_anchor', 'Use inventoried paths and valid line ranges (within the code cell for notebooks)', sid,
                    prefix + '/evidence/' + str(number))
                evidence_gaps += 1
        if group == 'steps':
            required = {'algorithms', 'inputs', 'outputs'} | {k for k in ('parameters', 'checks') if item[k]}
        elif group == 'workflows':
            required = {'steps', 'inputs', 'outputs'}
        else:
            required = {'entrypoints', 'tasks', 'lifecycle'} | ({'bindings'} if execution['bindings'] else set())
            if execution['backend'] == 'slurm':
                required.add('slurm')
        missing = required - supported
        if missing:
            gap('source_anchor', 'Missing source anchors for ' + ', '.join(sorted(missing)), sid, prefix + '/evidence')
            evidence_gaps += 1
    used = {node['uses'] for workflow in draft['workflows'] for node in workflow['steps']}
    for sid in sorted({s['id'] for s in draft['steps']} - used):
        gap('workflow_coverage', 'Scientific step has no documented workflow invocation', sid, '/pipeline.yaml/workflows')
    result['coverage_ok'] = not any(g['code'] in (
        'native_coverage', 'wrapper', 'parameter_binding', 'execution_binding', 'workflow_coverage',
        'workflow_reference', 'execution_reference') for g in gaps)
    result['evidence_ok'] = evidence_gaps == 0
    result['unknowns'] = {s['id']: s['unknowns'] for s in draft['steps'] if s.get('unknowns')}
    return result


def review_findings(root, work, review_path, contract_hash):
    review = json.loads(Path(review_path).read_text(), object_pairs_hook=pipeline.unique_pairs)
    errors = record_errors(review, 'review')
    if errors:
        raise ValueError('Review schema: ' + json.dumps(errors))
    index = json.loads((work / 'index.json').read_text())
    draft, execution = (pipeline.load(work / name) for name in pipeline.DOCUMENTS)
    expected = [s['id'] for s in draft['steps']]
    if review['contract_sha256'] != contract_hash or review['covered_steps'] != expected:
        raise ValueError('Review must cover all scientific steps and the exact hash of both documents')
    workflows = [w['id'] for w in draft['workflows']]
    if review['covered_workflows'] != workflows:
        raise ValueError('Review must cover all declared workflows')
    if review['covered_tasks'] != [t['id'] for t in execution['tasks']]:
        raise ValueError('Review must cover all execution tasks')
    for finding in review['findings']:
        if finding['step'] is not None and finding['step'] not in expected:
            raise ValueError('Review refers to an unknown step')
        for anchor in finding['evidence']:
            path, (first, last) = anchor['path'], anchor['lines']
            if path not in index['files'] or not 1 <= first <= last <= len(pipeline.source_lines(root, anchor)):
                raise ValueError('Review evidence must point into the inventoried source')
    return review['findings']


def publication_marker(work):
    return {'task': str(work), 'contract_sha256': pipeline.contract_hash(work)}


def publish(root, work, review_path, *, publication=None):
    result = assess(root, work, publication=publication)
    findings = review_findings(root, work, review_path, result.get('contract_sha256'))
    if result['gaps'] or any(f['severity'] == 'error' for f in findings):
        raise ValueError('Current static acceptance and source review with no blocking corrections are required')
    # A pair cannot be atomically replaced. Block inspection until both files are
    # installed, and retain the task's persisted intent for recovery after a crash.
    marker = root / pipeline.PUBLISHING
    staged = {}
    try:
        for name in pipeline.DOCUMENTS:
            with tempfile.NamedTemporaryFile(dir=root, prefix='.annotation-', delete=False) as stream:
                staged[name] = Path(stream.name)
                stream.write((work / name).read_bytes())
                stream.flush()
                os.fsync(stream.fileno())
        if not marker.exists():
            with tempfile.NamedTemporaryFile(dir=root, prefix='.annotation-', delete=False) as stream:
                staged['marker'] = Path(stream.name)
                stream.write((json.dumps(publication_marker(work)) + '\n').encode())
                stream.flush()
                os.fsync(stream.fileno())
            os.link(staged['marker'], marker)  # Exclusive ownership; do not replace another task's marker.
        elif json.loads(marker.read_text()) != publication_marker(work):
            raise ValueError('Publication marker belongs to another task or different draft')
        for name in reversed(pipeline.DOCUMENTS):  # Execution first; scientific contract last.
            if not (root / name).exists() or digest(root / name) != digest(staged[name]):
                os.replace(staged[name], root / name)
        marker.unlink()
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
    return {**result, 'published': str(root / 'pipeline.yaml'), 'semantic_review': 'model_reviewed',
            'execution': str(root / 'execution.yaml'),
            'warnings': [f for f in findings if f['severity'] == 'warning']}


def state_at(work):
    state = json.loads((work / 'state.json').read_text())
    if errors := record_errors(state, 'state'):
        raise ValueError('Invalid task state: ' + json.dumps(errors))
    if state['inventory_sha256'] != digest(work / 'index.json') or state['policy_sha256'] != policy_digest():
        raise ValueError('Task inventory or annotation policy changed; start a new task')
    basis = state['basis']
    if basis:
        for field in ('contract', 'review'):
            path = (work / basis[field]).resolve()
            if not path.is_relative_to(work):
                raise ValueError('Reviewed baseline artifacts changed')
            actual = pipeline.contract_hash(path) if field == 'contract' else digest(path)
            if actual != basis[field + '_sha256']:
                raise ValueError('Reviewed baseline artifacts changed')
    return state


def assess_task(root, work, state):
    if state['pipeline'] != str(root):
        raise ValueError('Task belongs to a different native pipeline')
    result = assess(root, work, publication=state['publication'])
    if state['publication'] and pipeline.document_hashes(work) != state['publication']:
        result['gaps'].append({'code': 'source_changed', 'step': None, 'field': '/',
                              'message': 'Drafts changed after publication intent was recorded'})
    if state['status'] == 'completed' and pipeline.contract_hash(root) != state['published_sha256']:
        result['gaps'].append({'code': 'destination_changed', 'step': None, 'field': '/pipeline.yaml',
                              'message': 'The published contract changed outside this task'})
    return result


def handoff(root, work, state, assessment, *, findings=None, review_error=None, session=None):
    gaps = assessment['gaps']
    stage = 'schema' if not assessment['schema_ok'] else 'coverage'
    action = 'write'
    warnings = []
    if any(g['code'] in ('source_changed', 'destination_changed') for g in gaps):
        stage, action = 'integrity', 'stop'
    elif not gaps:
        stage, action = 'review', 'review'
        if review_error:
            gaps = [{'code': 'review_schema', 'step': None, 'field': '/review', 'message': review_error}]
        elif findings is not None:
            gaps = [{k: v for k, v in f.items() if k != 'severity'} for f in findings if f['severity'] == 'error']
            warnings = [f for f in findings if f['severity'] == 'warning']
            stage, action = ('review', 'write') if gaps else ('complete', 'publish')
    result = {'version': 1, 'round': state['rounds'], 'stage': stage, 'next_action': action,
              'reason': 'Resolve blocking findings' if gaps else 'Static acceptance passed; source review decides publication',
              'contract_sha256': assessment.get('contract_sha256'), 'blocking': gaps, 'warnings': warnings,
              'basis': state['basis'], 'reviewed_basis': None, 'review_scope': None, 'session': session}
    if errors := record_errors(result, 'handoff'):
        raise ValueError('Invalid handoff: ' + json.dumps(errors))
    return result


def finish_round(root, work):
    state = state_at(work)
    if state['pending'] is None:
        return state
    folder = work / 'rounds' / f"{state['rounds']:03d}"
    assessment = assess_task(root, work, state)
    findings, review_error = None, None
    if state['pending'] == 'review':
        if pipeline.contract_hash(folder) != pipeline.contract_hash(work):
            assessment['gaps'].append({'code': 'source_changed', 'step': None, 'field': '/pipeline.yaml',
                                       'message': 'Reviewer modified a contract document; publication is blocked'})
        elif not assessment['gaps']:
            try:
                findings = review_findings(root, work, folder / 'review.json', assessment['contract_sha256'])
                state['basis'] = {'contract': str(folder.relative_to(work)),
                                  'contract_sha256': pipeline.contract_hash(folder),
                                  'review': str((folder / 'review.json').relative_to(work)),
                                  'review_sha256': digest(folder / 'review.json')}
            except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
                review_error = str(exc)
    else:
        snapshot(work, folder)
    previous = json.loads((folder / 'handoff.json').read_text())
    result = handoff(root, work, state, assessment, findings=findings, review_error=review_error, session=previous['session'])
    if state['pending'] == 'review':
        result['reviewed_basis'] = previous['basis']
        result['review_scope'] = 'changes_and_impacts' if previous['basis'] else 'full'
    # Sort stable issue identities: formatting/order changes are not progress.
    signature = sorted({json.dumps([g['code'], g['step'], g['field']]) for g in result['blocking']})
    if signature and state['status'] != 'interrupted':
        state['stalled_rounds'] = state['stalled_rounds'] + 1 if signature == state['last_blockers'] else 0
        state['last_blockers'] = signature
    state['pending'] = None
    if result['next_action'] == 'stop':
        state['status'] = 'blocked'
    save(folder / 'assessment.json', assessment)
    save(folder / 'handoff.json', result, 'handoff')
    save(work / 'state.json', state, 'state')
    return state


def advance(root, work, *, max_rounds=None, session=None):
    """Assess before allocating a model turn; recovery never copies the task."""
    state = state_at(work)
    if state['pending'] is not None:
        state = finish_round(root, work)  # interrupted call may have left valid output
    if max_rounds is not None:
        if max_rounds < state['rounds'] or max_rounds < 1:
            raise ValueError('Round budget cannot be below already consumed rounds')
        state['max_rounds'] = max_rounds
    assessment = assess_task(root, work, state)
    findings = None
    if state['basis'] and assessment.get('contract_sha256') == state['basis']['contract_sha256']:
        findings = review_findings(root, work, work / state['basis']['review'], assessment['contract_sha256'])
    result = handoff(root, work, state, assessment, findings=findings, session=session)
    if state['rounds'] and not result['blocking'] and result['next_action'] == 'review':
        prior = json.loads((work / 'rounds' / f"{state['rounds']:03d}" / 'handoff.json').read_text())
        if prior['contract_sha256'] == result['contract_sha256'] and prior['next_action'] == 'review':
            result['blocking'] = prior['blocking']
    if state['status'] == 'blocked':
        result['next_action'], result['stage'] = 'stop', 'integrity'
    if result['next_action'] == 'stop':
        state['status'] = 'blocked'
    elif result['next_action'] == 'publish':
        if state['status'] == 'completed':
            return {'status': 'completed', 'task': str(work), 'rounds': state['rounds'],
                    'published': str(root / 'pipeline.yaml'), 'execution': str(root / 'execution.yaml'),
                    'warnings': result['warnings'], 'runtime_status': 'not_run'}
        # Persist both intended file hashes before replacing either destination.
        state['publication'] = pipeline.document_hashes(work)
        state['published_sha256'] = assessment['contract_sha256']
        save(work / 'state.json', state, 'state')
        publication = publish(root, work, work / state['basis']['review'], publication=state['publication'])
        state['status'], state['error'] = 'completed', None
        save(work / 'state.json', state, 'state')
        return {'status': 'completed', 'task': str(work), 'rounds': state['rounds'], **publication}
    elif state['stalled_rounds'] >= 2:
        state['status'] = 'stalled'
    elif state['rounds'] >= state['max_rounds']:
        state['status'] = 'exhausted'
    else:
        state['rounds'] += 1
        state['status'], state['error'], state['pending'] = 'active', None, result['next_action']
        folder = work / 'rounds' / f"{state['rounds']:03d}"
        folder.mkdir()
        result['round'] = state['rounds']
        if state['pending'] == 'review':
            snapshot(work, folder)
        save(folder / 'handoff.json', result, 'handoff')
        save(work / 'state.json', state, 'state')
        return {'status': 'active', 'task': str(work), 'folder': str(folder), 'handoff': result,
                'pipeline_schema': str(pipeline.SCHEMA), 'execution_schema': str(pipeline.EXECUTION_SCHEMA),
                'record_schema': str(RECORD_SCHEMA)}
    save(work / 'state.json', state, 'state')
    return {'status': state['status'], 'task': str(work), 'rounds': state['rounds'],
            'reason': state['status'], 'handoff': result, 'runtime_status': 'not_run'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'check', 'advance', 'finish', 'interrupt'))
    parser.add_argument('pipeline')
    parser.add_argument('work')
    parser.add_argument('--max-rounds', type=int)
    parser.add_argument('--session')
    parser.add_argument('--error')
    parser.add_argument('--light', action='store_true', help='Schema/reference feedback without task acceptance')
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run inside a Slurm allocation')
    root, work = Path(args.pipeline).resolve(), Path(args.work).resolve()
    if work.is_relative_to(root):
        parser.error('Keep annotation evidence outside the native source directory')
    if args.action == 'init':
        result = initialize(root, work, args.max_rounds if args.max_rounds is not None else 12)
    elif args.action == 'check':
        result = check_draft(work) if args.light else assess_task(root, work, state_at(work))
    elif args.action == 'advance':
        result = advance(root, work, max_rounds=args.max_rounds, session=args.session)
    elif args.action == 'finish':
        result = finish_round(root, work)
    else:
        result = state_at(work)
        result['status'], result['error'] = 'interrupted', args.error or 'Model invocation interrupted'
        save(work / 'state.json', result, 'state')
    print(json.dumps(result, indent=2))
    if args.action == 'check' and result['gaps']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
