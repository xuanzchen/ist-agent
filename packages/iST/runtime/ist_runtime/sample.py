"""Small sample coordinator: survey, calibrate, validate, release and collect.

The five tools drive transitions. Ordinary code owns dependencies and budgets;
Magenta proposes candidates and selects a configuration before validation.
"""
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from . import control, diagnostics

SOURCES = ('sample.py', 'sample_worker.py', 'control.py', 'worker.py', 'qc.py', 'diagnostics.py', 'diagnostic_worker.py', 'decoder_diagnostics.py')
DEFAULTS = {'calibration_count': 1, 'validation_count': 1, 'max_candidates': 2, 'max_parallel': 2}
ROI_SOURCES = ('sample.py', 'control.py', 'starmap.py', 'starmap_worker.py', 'starmap_qc.py',
               'segmentation.py', 'segmentation_worker.py', 'clustermap.py', 'contracts.py',
               'coordinates.py', 'worker.py', 'qc.py')


def sources_for(site):
    return ROI_SOURCES if site.get('route') == 'starmap-pystar' else SOURCES


def options_for(site, options=None):
    roi = site.get('route') == 'starmap-pystar'
    defaults = {'max_candidates': 1, 'max_parallel': 1} if roi else DEFAULTS
    options = {} if options is None else options
    if not isinstance(options, dict) or set(options) - set(defaults):
        raise ValueError('Sample options: ' + ', '.join(defaults))
    settings = {**defaults, **options}
    limits = {'max_candidates': 1, 'max_parallel': 1} if roi else {
        'calibration_count': 20, 'validation_count': 20, 'max_candidates': 3, 'max_parallel': 2}
    for key, maximum in limits.items():
        if type(settings[key]) is not int or not 1 <= settings[key] <= maximum:
            raise ValueError('Invalid sample option: ' + key)
    return settings


def read(path):
    return json.loads(Path(path).read_text())


def record(root, name, value):
    path = root / name
    if path.exists():
        if read(path) != value:
            raise ValueError('Existing sample decision differs: ' + name)
        return
    control.write_new(path, value)
    path.chmod(0o444)
    with (root / 'events.jsonl').open('a') as log:
        log.write(json.dumps({'time': datetime.now(timezone.utc).isoformat(), 'record': name,
                              'sha256': control.sha256(path)}) + '\n')


def bindings(site, run_id):
    root = control.run_directory(site, run_id)
    manifest = read(root / 'sample.json')
    return root, manifest, manifest['site']


def create(site, run_id, options=None):
    root = control.run_directory(site, run_id)
    roi = site.get('route') == 'starmap-pystar'
    if len(run_id) > 32:
        raise ValueError('Sample run IDs have at most 32 characters')
    settings = options_for(site, options)
    inputs = control.acquisition(site)
    if not roi and settings['calibration_count'] + settings['validation_count'] >= len(inputs['fovs']):
        raise ValueError('Keep disjoint calibration, validation and remaining production FOVs')
    if roi and inputs['fovs'] != [1]:
        raise ValueError('STARmap sample entry currently qualifies one ROI from FOV 1')
    control.check_pipeline(site)
    sources = {name: control.sha256(Path(__file__).parent / name) for name in sources_for(site)}
    manifest = {'version': 1, 'sample_id': run_id, 'route': site.get('route', 'merfish-pipefish'), 'site': site,
                'inputs': inputs, 'options': settings, 'sources': sources}
    if roi:
        manifest.update(scope='single_roi', baseline_threshold=.1, max_jobs=2,
            limitations=[*inputs['limits'], inputs['processing_history'],
                         'One ROI: no disjoint calibration/validation/production FOVs or generalization claim',
                         'PI watershed territories and ClusterMap molecule groups are estimates, not reference cells'])
    else:
        manifest.update({
                'baseline_threshold': .01,
                'diagnostics_required': True,
                'decoder_evidence_required': True,
                'max_jobs': len(inputs['fovs']) + (settings['max_candidates'] + 1) * settings['calibration_count']
                            + settings['validation_count'] + 2,
                'criterion': 'Exploratory: each FOV retains >=90% genes and reduces normalized blank ratio >=20%',
                'limitations': ['Collected three-FOV example; all FOVs have prior development exposure',
                                'Validation role is procedural, not an independent biological holdout',
                                'Blank ratio is a control proxy, not calibrated FDR',
                                'Outputs retain FOV-local coordinates; no global mosaic or overlap deduplication']})
    with control.run_lock(root):
        if (root / 'request.json').exists():
            raise ValueError('Run ID already belongs to a numerical run')
        record(root, 'sample.json', manifest)
    return advance(site, run_id)


def task(manifest, variant, fov=None):
    suffix = variant if fov is None else f'{variant}-f{fov}'
    return {'run_id': manifest['sample_id'] + '-' + suffix, 'variant': variant, 'fov': fov}


def tasks(root, manifest):
    candidates = [read(path) for path in sorted(root.glob('candidate-*.json'))]
    if manifest.get('scope') == 'single_roi':
        return candidates, [task(manifest, v, 1) for v in ['b', *[c['id'] for c in candidates]]]
    all_tasks = [task(manifest, 'survey'), task(manifest, 'export')]
    for variant in ['b', *[c['id'] for c in candidates]]:
        all_tasks += [task(manifest, variant, fov) for fov in manifest['inputs']['fovs']]
    if manifest.get('diagnostics_required'):
        all_tasks += [task(manifest, 'd', fov) for fov in manifest['inputs']['fovs']]
    return candidates, all_tasks


def completed(site, item):
    return control.collect(site, item['run_id'])


def compare_fovs(site, manifest, selection, fovs):
    if selection == 'b':
        for fov in fovs:
            completed(site, task(manifest, 'b', fov))
        return {'eligible': True, 'comparisons': [], 'meaning': 'Baseline retained; no improvement claim'}
    comparisons = [control.compare(site, task(manifest, 'b', f)['run_id'], task(manifest, selection, f)['run_id'])
                   for f in fovs]
    return {'eligible': all(c['candidate_selected'] for c in comparisons), 'comparisons': comparisons,
            'meaning': 'Exploratory proxy gate; biological status remains review_required'}


def progress(root, manifest, site):
    candidates, all_tasks = tasks(root, manifest)
    states = {}
    for item in all_tasks:
        directory = control.run_directory(site, item['run_id'])
        if (directory / 'request.json').exists():
            if (directory / 'receipt.json').exists():
                receipt = read(directory / 'receipt.json')
                states[item['run_id']] = {'workflow_state': receipt['status'], 'error': receipt.get('error'),
                                          'job_id': receipt.get('job_id')}
            else:
                states[item['run_id']] = control.status(site, item['run_id'], wait_seconds=0)
    result = {'sample_id': manifest['sample_id'], 'runs': states, 'candidates': candidates,
              'budget': {'submitted': len(states), 'max_jobs': manifest['max_jobs'],
                         'max_candidates': manifest['options']['max_candidates'],
                         'max_parallel': manifest['options']['max_parallel']},
              'limitations': manifest['limitations'], 'sample_directory': str(root)}
    bad = [rid for rid, s in states.items() if s['workflow_state'] in ('failed', 'submission_unknown') or
           (s.get('scheduler_state') and s['scheduler_state'].split()[0] not in
            ('PENDING', 'RUNNING', 'CONFIGURING', 'COMPLETING', 'COMPLETED')) or
           (s.get('scheduler_state') == 'COMPLETED' and s['workflow_state'] != 'passed')]
    if bad:
        return {**result, 'phase': 'review_required', 'reason': 'Failed or uncertain child jobs; no replay', 'affected_runs': bad}, []

    def stage(name, wanted):
        pending = [t for t in wanted if states.get(t['run_id'], {}).get('workflow_state') != 'passed']
        return ({**result, 'phase': name}, pending) if pending else None

    if manifest.get('scope') == 'single_roi':
        result.update(scope='single_roi', split={'analysis': [1]}, scientific_status='review_required',
                      validation={'eligible': None, 'meaning': 'Not available: one ROI; no independent validation FOV'})
        baseline = task(manifest, 'b', 1)
        waiting = stage('analysis', [baseline])
        if waiting:
            return waiting
        base = completed(site, baseline)
        result.update(qc=base['qc'], selection={'id': 'b', 'spot_threshold': manifest['baseline_threshold'],
                      'reason': 'Fixed PyStar + PI baseline; optional ClusterMap output remains a separate comparison'},
                      deliverables_run=baseline['run_id'], comparisons={})
        result['images'] = [str(Path(base['run_directory']) / row['path']) for row in base['outputs'] if row['path'].endswith('.png')]
        waiting = stage('segmentation', [task(manifest, c['id'], 1) for c in candidates])
        if waiting:
            return waiting
        for candidate in candidates:
            if candidate['parent_receipt_sha256'] != control.sha256(Path(base['run_directory']) / 'receipt.json'):
                raise ValueError('ROI candidate parent receipt changed')
            child = task(manifest, candidate['id'], 1)
            comparison = control.compare(site, baseline['run_id'], child['run_id'])
            result['comparisons'][candidate['id']] = comparison
            result['images'].append(str(control.run_directory(site, child['run_id']) / 'outputs/overlay.png'))
        return {**result, 'phase': 'complete', 'next_action': 'Review the baseline. A justified ClusterMap comparison is optional; publish with stage=delivery.'}, []

    survey = task(manifest, 'survey')
    waiting = stage('survey', [survey])
    if waiting:
        return waiting
    survey_result = completed(site, survey)
    survey_data = read(Path(survey_result['run_directory']) / 'outputs/survey.json')
    split = survey_data['split']
    result['survey'] = survey_data
    result['split'] = split
    baselines = [task(manifest, 'b', f) for f in split['calibration']]
    wanted = baselines + [task(manifest, c['id'], f) for c in candidates for f in split['calibration']]
    waiting = stage('calibration', wanted)
    if waiting:
        return waiting
    result['calibration_qc'] = {str(t['fov']): completed(site, t)['qc'] for t in baselines}
    result['calibration_comparisons'] = {c['id']: compare_fovs(site, manifest, c['id'], split['calibration']) for c in candidates}
    if manifest.get('diagnostics_required'):
        diagnostic_tasks = [task(manifest, 'd', f) for f in split['calibration']]
        waiting = stage('diagnostics', diagnostic_tasks)
        if waiting:
            return waiting
        result['diagnostics'] = {str(t['fov']): diagnostics.collect(site, t['run_id']) for t in diagnostic_tasks}
    if not (root / 'selection.json').exists():
        return {**result, 'phase': 'choose', 'next_action': 'Diagnose first. Zero candidates is valid; select b when evidence is insufficient. Candidates require an evidence-linked assessment.'}, []
    selection = read(root / 'selection.json')
    if selection['sample_manifest_sha256'] != control.sha256(root / 'sample.json') or selection['survey_receipt_sha256'] != control.sha256(Path(survey_result['run_directory']) / 'receipt.json'):
        raise ValueError('Selection input identity changed')
    result['selection'] = selection
    chosen = selection['id']
    wanted = [task(manifest, v, f) for f in split['validation'] for v in dict.fromkeys(['b', chosen])]
    waiting = stage('validation', wanted)
    if waiting:
        return waiting
    validation = compare_fovs(site, manifest, chosen, split['validation'])
    result['validation'] = validation
    if not validation['eligible']:
        return {**result, 'phase': 'review_required', 'reason': 'Frozen configuration failed validation; no production or retuning'}, []
    if not (root / 'release.json').exists():
        return {**result, 'phase': 'release'}, []
    release = read(root / 'release.json')
    if release['selection_sha256'] != control.sha256(root / 'selection.json'):
        raise ValueError('Frozen selection changed after release')
    result['release'] = release
    wanted = [task(manifest, chosen, f) for f in manifest['inputs']['fovs']]
    waiting = stage('production', wanted)
    if waiting:
        return waiting
    waiting = stage('export', [task(manifest, 'export')])
    if waiting:
        return waiting
    final = completed(site, task(manifest, 'export'))
    return {**result, 'phase': 'complete', 'qc': final['qc'], 'deliverables_run': final['run_id'],
            'scientific_status': 'review_required'}, []


def status(site, run_id, wait_seconds=0):
    if type(wait_seconds) is not int or not 0 <= wait_seconds <= 20:
        raise ValueError('wait_seconds must be an integer from 0 to 20')
    root, manifest, stored = bindings(site, run_id)
    result, _ = progress(root, manifest, stored)
    if wait_seconds:
        pending = [rid for rid, s in result['runs'].items() if s['workflow_state'] not in ('passed', 'failed', 'submission_unknown')]
        if pending:
            control.status(stored, pending[0], wait_seconds=wait_seconds)
            result, _ = progress(root, manifest, stored)
    return result


def launch_auxiliary(root, manifest, site, item):
    names = ('sample_worker.py', 'worker.py', 'qc.py')
    intent = {'run_id': item['run_id'], 'stage': 'sample_' + item['variant'],
              'sample_id': manifest['sample_id'], 'sample_manifest_sha256': control.sha256(root / 'sample.json'),
              'inputs': manifest['inputs'], 'options': manifest['options'],
              'pipeline_commit': site['pipeline_commit'], 'numerical_python': site['numerical_python'],
              'worker_sources': {name: manifest['sources'][name] for name in names},
              'limitations': manifest['limitations']}
    if item['variant'] == 'export':
        release = read(root / 'release.json')
        intent['release'] = release
        intent['selection_sha256'] = control.sha256(root / 'selection.json')
        intent['release_sha256'] = control.sha256(root / 'release.json')
        intent['children'] = []
        for fov in manifest['inputs']['fovs']:
            child = task(manifest, release['id'], fov)
            result = completed(site, child)
            directory = Path(result['run_directory'])
            intent['children'].append({'fov': fov, 'run_id': child['run_id'], 'directory': str(directory),
                                        'receipt_sha256': control.sha256(directory / 'receipt.json')})
    return control.launch(site, intent, 'sample_worker.py')


def advance(site, run_id, action='advance', magnitude_threshold=None, selection=None, reason=None, assessment=None, method=None):
    root, manifest, stored = bindings(site, run_id)
    if action not in ('advance', 'candidate', 'select'):
        raise ValueError('Sample action must be create, advance, candidate or select')
    if action != 'candidate' and magnitude_threshold is not None or action != 'select' and selection is not None:
        raise ValueError('Threshold requires candidate; selection requires select')
    if action != 'candidate' and assessment is not None:
        raise ValueError('Assessment applies to candidate proposals')
    roi = manifest.get('scope') == 'single_roi'
    if roi and (magnitude_threshold is not None or selection is not None or action == 'select'):
        raise ValueError('Single-ROI STARmap keeps its fixed baseline; no threshold tuning or automatic promotion')
    if method is not None and (not roi or action != 'candidate' or method != 'clustermap'):
        raise ValueError('Sample method selection currently supports one STARmap ClusterMap comparison')
    for name, expected in manifest['sources'].items():
        if control.sha256(Path(__file__).parent / name) != expected:
            raise ValueError('Sample execution code changed; use a new sample ID')
    if control.acquisition(stored) != manifest['inputs']:
        raise ValueError('Sample acquisition changed')
    control.check_pipeline(stored)
    with control.run_lock(root):
        result, wanted = progress(root, manifest, stored)
        if action in ('candidate', 'select'):
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
                raise ValueError('Record a concise scientific reason for candidate/selection')
            if roi:
                from .segmentation import method_contract, resolve_parameters
                if method != 'clustermap':
                    raise ValueError('STARmap candidate requires method=clustermap')
                parameters = resolve_parameters(method_contract()['parameters'], assessment)
                if result['candidates']:
                    if result['candidates'][0]['parameters'] != parameters:
                        raise ValueError('ROI candidate budget exhausted; use a new attempt for changed settings')
                    return {**result, 'reused_candidate': 'clustermap'}
                if result['phase'] != 'complete':
                    raise ValueError('Inspect a completed baseline before proposing segmentation')
                record(root, 'candidate-clustermap.json', {'id': 'clustermap', 'method': method,
                    'parameters': parameters, 'reason': reason,
                    'parent_receipt_sha256': control.sha256(control.run_directory(stored, task(manifest, 'b', 1)['run_id']) / 'receipt.json')})
            elif action == 'candidate':
                if type(magnitude_threshold) not in (int, float) or not math.isfinite(magnitude_threshold) or not 0 < magnitude_threshold < 1:
                    raise ValueError('Candidate threshold must be finite in (0, 1); native CLI changes units at 1')
                existing = next((c for c in result['candidates'] if c['magnitude_threshold'] == magnitude_threshold), None)
                if existing:
                    return {**result, 'reused_candidate': existing['id']}
                if result['phase'] != 'choose' or len(result['candidates']) >= manifest['options']['max_candidates']:
                    raise ValueError('Candidate creation is closed or its budget is exhausted')
                if magnitude_threshold == manifest['baseline_threshold']:
                    raise ValueError('Select b to retain the baseline')
                checked = diagnostics.assess_candidate(stored, assessment,
                    [task(manifest, 'b', f)['run_id'] for f in result['split']['calibration']],
                    require_decoder=manifest.get('decoder_evidence_required', False))
                cid = 'c' + str(len(result['candidates']) + 1)
                record(root, f'candidate-{cid}.json', {'id': cid, 'magnitude_threshold': magnitude_threshold,
                                                     'reason': reason, 'assessment': checked})
            else:
                if (root / 'selection.json').exists():
                    if read(root / 'selection.json')['id'] != selection:
                        raise ValueError('Selection is frozen before validation')
                    return result
                choices = {'b': manifest['baseline_threshold'], **{c['id']: c['magnitude_threshold'] for c in result['candidates']}}
                if result['phase'] != 'choose' or selection not in choices:
                    raise ValueError('Select a completed calibration candidate or b')
                assessment = compare_fovs(stored, manifest, selection, result['split']['calibration'])
                if not assessment['eligible']:
                    raise ValueError('Candidate fails the declared calibration gate')
                record(root, 'selection.json', {'id': selection, 'magnitude_threshold': choices[selection],
                                                'reason': reason, 'calibration': assessment,
                                                'survey_receipt_sha256': control.sha256(control.run_directory(stored, run_id + '-survey') / 'receipt.json'),
                                                'sample_manifest_sha256': control.sha256(root / 'sample.json')})
            result, wanted = progress(root, manifest, stored)
        if result['phase'] == 'release':
            record(root, 'release.json', {'id': result['selection']['id'],
                     'magnitude_threshold': result['selection']['magnitude_threshold'],
                     'selection_sha256': control.sha256(root / 'selection.json'), 'validation': result['validation'],
                     'scientific_status': 'review_required', 'criterion': manifest['criterion']})
            result, wanted = progress(root, manifest, stored)
        active = sum(s['workflow_state'] not in ('passed', 'failed') for s in result['runs'].values())
        slots = manifest['options']['max_parallel'] - active
        submitted = []
        for item in [t for t in wanted if t['run_id'] not in result['runs']][:max(0, slots)]:
            if len(result['runs']) + len(submitted) >= manifest['max_jobs']:
                raise ValueError('Sample job budget exhausted')
            if roi:
                if item['variant'] == 'b':
                    submitted.append(control.submit(stored, item['run_id'], fov=1, spot_threshold=manifest['baseline_threshold']))
                else:
                    proposal = result['candidates'][0]
                    submitted.append(control.submit(stored, item['run_id'], stage='segmentation', method=proposal['method'],
                        parent_run_id=task(manifest, 'b', 1)['run_id'], parameters=proposal['parameters']))
            elif item['fov'] is None:
                submitted.append(launch_auxiliary(root, manifest, stored, item))
            elif item['variant'] == 'd':
                submitted.append(control.submit(stored, item['run_id'], stage='diagnostics',
                    parent_run_id=task(manifest, 'b', item['fov'])['run_id'],
                    parameters={'decoder': manifest.get('decoder_evidence_required', False)}))
            else:
                threshold = manifest['baseline_threshold'] if item['variant'] == 'b' else next(
                    c['magnitude_threshold'] for c in result['candidates'] if c['id'] == item['variant'])
                baseline = task(manifest, 'b', item['fov'])['run_id']
                parent = baseline if item['variant'] != 'b' and result['runs'].get(baseline, {}).get('workflow_state') == 'passed' else None
                # A candidate must wait for the same-FOV baseline before reusing it.
                if item['variant'] != 'b' and item['fov'] in result.get('split', {}).get('validation', []) and parent is None:
                    continue
                context = {'sample_id': run_id, 'sample_manifest_sha256': control.sha256(root / 'sample.json'),
                           'role': next(key for key, fovs in result['split'].items() if item['fov'] in fovs)}
                if (root / 'selection.json').exists():
                    context['selection_sha256'] = control.sha256(root / 'selection.json')
                if (root / 'release.json').exists():
                    context['release_sha256'] = control.sha256(root / 'release.json')
                submitted.append(control.submit(stored, item['run_id'], item['fov'], threshold,
                                                parent_run_id=parent, sample_context=context))
        return {**progress(root, manifest, stored)[0], 'submitted': submitted}


def collect(site, run_id):
    result = status(site, run_id)
    if result['phase'] != 'complete':
        raise ValueError('Sample is not complete; inspect status and advance eligible work')
    _, _, stored = bindings(site, run_id)
    final = control.collect(stored, result['deliverables_run'])
    return {**result, 'outputs': final['outputs'], 'output_directory': final['run_directory']}


def compare(site, run_id):
    result = status(site, run_id)
    return {key: result[key] for key in ('sample_id', 'phase', 'split', 'calibration_comparisons', 'selection',
                                         'validation', 'release', 'limitations', 'scope', 'comparisons') if key in result}
