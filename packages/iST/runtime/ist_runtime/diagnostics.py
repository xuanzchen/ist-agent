"""Verified diagnostic artifacts and evidence references, without another agent loop."""
import json
import math
from pathlib import Path
import subprocess

from . import control


def submit(site, run_id, parent_run_id, parameters=None):
    parameters = {} if parameters is None else parameters
    if not isinstance(parameters, dict) or set(parameters) - {'decoder'} or type(parameters.get('decoder', False)) is not bool:
        raise ValueError('Diagnostic parameters: decoder (boolean) only')
    if not parent_run_id or parent_run_id == run_id:
        raise ValueError('Diagnostics require a distinct completed analysis parent')
    parent_dir = control.run_directory(site, parent_run_id)
    result = control.collect(site, parent_run_id)
    request = json.loads((parent_dir / 'request.json').read_text())
    previous = request['intent']
    if previous.get('route', 'merfish-pipefish') != 'merfish-pipefish' or previous.get('stage', 'analysis') != 'analysis':
        raise ValueError('Diagnostics currently support MERFISH analysis outputs')
    verified = {row['path']: row['sha256'] for row in result['outputs']}
    paths = {}
    for name in ('transcripts.csv', 'cells.tif'):
        relative = 'outputs/' + name
        if relative not in verified:
            raise ValueError('Parent receipt is missing ' + relative)
        paths[name] = {'path': str(parent_dir / relative), 'sha256': verified[relative]}
    fov = previous['source_fov']
    source = {row['path']: row['sha256'] for row in previous['inputs']['files']}
    for name in [f'nuclei-fov_{fov:03d}-Z0-H0-C0.tiff',
                 *[f'primary_images-fov_{fov:03d}-Z0-H0-C{c}.tiff' for c in (0, 1)]]:
        relative = 'raw_images/' + name
        path = Path(request['site']['dataset_root']) / relative
        if relative not in source or control.sha256(path) != source[relative]:
            raise ValueError('Diagnostic source is absent or changed: ' + relative)
        paths[name] = {'path': str(path), 'sha256': source[relative]}
    for name in ('request.json', 'receipt.json'):
        paths['parent_' + name] = {'path': str(parent_dir / name), 'sha256': control.sha256(parent_dir / name)}
    decoder = prepare_decoder(parent_dir, request, paths) if parameters.get('decoder') else None
    code = Path(__file__).parent
    intent = {'run_id': run_id, 'stage': 'diagnostics', 'source_fov': fov,
              'route': 'merfish-pipefish', 'parent_run_id': parent_run_id,
              'inputs': paths, 'baseline_qc': result['qc'],
              'magnitude_threshold': previous['magnitude_threshold'],
              'decoder': decoder,
              'worker_sources': {name: control.sha256(code / name) for name in
                                 ('diagnostic_worker.py', 'worker.py', 'decoder_diagnostics.py')},
              'numerical_python': request['site']['numerical_python']}
    parent = {'run_id': parent_run_id, 'directory': str(parent_dir),
              'receipt_sha256': paths['parent_receipt.json']['sha256']}
    return control.launch({**site, 'numerical_python': intent['numerical_python']}, intent, 'diagnostic_worker.py', parent)


def installed_decoder_core(python):
    """Ask the configured interpreter; site-packages layout depends on the environment."""
    code = ("import importlib.util; from pathlib import Path; "
            "spec = importlib.util.find_spec('starfish'); print(Path(spec.origin).parent / 'core')")
    try:
        location = subprocess.check_output([python, '-c', code], text=True,
                                           stderr=subprocess.PIPE, timeout=30).strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError('Cannot identify starfish in the configured numerical Python') from error
    path = Path(location)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError('Cannot identify the installed decoder source')
    return path


def prepare_decoder(parent, request, paths):
    from urllib.parse import unquote, urlparse
    from .decoder_diagnostics import PIPEFISH_COMMIT, STARFISH_COMMIT, SOURCE_FILES
    receipt = json.loads((parent / 'receipt.json').read_text())
    if request['intent']['pipeline_commit'] != PIPEFISH_COMMIT:
        raise ValueError('Decoder observation requires the qualified PIPEFISH revision')
    control.check_pipeline(request['site'])
    driver = Path(request['site']['pipeline_root']) / 'bin/starfishDriver.py'
    stage = next(row for row in receipt['stages'] if row['stage'] == 'decode')
    if control.sha256(driver) != stage['script_sha256']:
        raise ValueError('Native decoder driver changed')
    args = stage['command'][stage['command'].index(str(driver))+1:]
    processed = Path(receipt['processed_directory']).resolve()
    if args[:2] != ['--tmp-prefix', 'pipeline'] or Path(args[args.index('--exp-loc')+1]).resolve() != processed:
        raise ValueError('Unexpected parent decoder invocation')
    if '--rescale' not in args or float(args[args.index('--magnitude-threshold')+1]) != request['intent']['magnitude_threshold']:
        raise ValueError('Parent decoder settings differ from recorded intent')
    for i, row in enumerate(receipt['preprocessing_files']):
        path = Path(receipt['preprocessing_root']) / row['path']
        if not path.resolve().is_relative_to(processed):
            continue
        if control.sha256(path) != row['sha256']:
            raise ValueError('Parent preprocessing changed')
        paths[f'decoder_processed_{i}'] = {'path': str(path), 'sha256': row['sha256']}
    if not any(key.startswith('decoder_processed_') for key in paths):
        raise ValueError('No verified decoder inputs')
    url = urlparse(receipt['starfish_direct_url']['url'])
    if url.scheme != 'file':
        raise ValueError('Expected the pinned local starfish source installation')
    source = Path(unquote(url.path))
    control.check_pipeline({'pipeline_root': str(source), 'pipeline_commit': STARFISH_COMMIT})
    core = installed_decoder_core(request['site']['numerical_python'])
    for i, name in enumerate(SOURCE_FILES):
        installed = core / name
        if control.sha256(installed) != control.sha256(source / 'starfish/core' / name):
            raise ValueError('Installed starfish differs from pinned source: ' + name)
        paths[f'decoder_code_{i}'] = {'path': str(installed), 'sha256': control.sha256(installed)}
    cdf = parent / 'tmp/pipeline/4_Decoded_pipeline/cdf/fov_00000_decoded.cdf'
    for name, path in [('decoder_driver', driver), ('decoder_parent_cdf', cdf)]:
        paths[name] = {'path': str(path), 'sha256': control.sha256(path)}
    return {'driver': str(driver), 'arguments': args, 'parent_cdf': str(cdf),
            'installed_core': str(core), 'pipefish_commit': PIPEFISH_COMMIT,
            'environment': receipt['environment']}


def collect(site, run_id):
    result = control.collect(site, run_id)
    root = Path(result['run_directory'])
    request = json.loads((root / 'request.json').read_text())['intent']
    if request.get('stage') != 'diagnostics':
        raise ValueError('Expected a diagnostics run')
    if not any(row['path'] == 'outputs/diagnostics.json' for row in result['outputs']):
        raise ValueError('Diagnostic report is not in the verified receipt')
    # Recheck lineage when evidence is used, not only when it was rendered.
    for row in request['inputs'].values():
        if control.sha256(row['path']) != row['sha256']:
            raise ValueError('Diagnostic input changed')
    control.collect(site, request['parent_run_id'])
    report = json.loads((root / 'outputs/diagnostics.json').read_text())
    result['diagnostics'] = report
    result['images'] = [{**panel, 'path': str(root / 'outputs' / panel['file'])} for panel in report['panels']]
    return result


def assess_candidate(site, assessment, parents, require_decoder=False):
    """Check provenance and parameter relevance. This does not prove a hypothesis."""
    required = {'objective', 'diagnostics', 'evidence', 'issue', 'hypothesis',
                'expected_change', 'tradeoff', 'stop_condition'}
    if not isinstance(assessment, dict) or set(assessment) != required:
        raise ValueError('Candidate parameters must contain an assessment: ' + ', '.join(sorted(required)))
    if assessment['objective'] not in ('normalized_blank_ratio', 'gene_transcripts'):
        raise ValueError('Magnitude changes need a decoding objective; assignment fraction is not detection sensitivity')
    for field in ('issue', 'hypothesis', 'expected_change', 'tradeoff', 'stop_condition'):
        if not isinstance(assessment[field], str) or not assessment[field].strip() or len(assessment[field]) > 2000:
            raise ValueError('Provide a concise ' + field)
    ids = assessment['diagnostics']
    if not isinstance(ids, list) or len(ids) != len(parents) or not all(isinstance(rid, str) for rid in ids) or len(set(ids)) != len(ids):
        raise ValueError('Reference one diagnostic run for each calibration baseline')
    reports, identities, seen = {}, {}, set()
    for rid in ids:
        result = collect(site, rid)
        report = result['diagnostics']
        seen.add(report['parent_run_id'])
        reports[rid] = report
        identities[rid] = control.sha256(Path(result['run_directory']) / 'receipt.json')
    if seen != set(parents):
        raise ValueError('Candidate evidence must come from calibration baselines, never validation/production')
    evidence = assessment['evidence']
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 20:
        raise ValueError('Reference observed numerical evidence')
    covered = set()
    for row in evidence:
        if not isinstance(row, dict) or set(row) != {'run_id', 'metric', 'value'}:
            raise ValueError('Evidence requires run_id, metric and observed value')
        report = reports.get(row['run_id'])
        if report is None or row['metric'] not in report['metrics']:
            raise ValueError('Unknown diagnostic evidence reference')
        observed = report['metrics'][row['metric']]
        value = row['value']
        if type(value) not in (int, float) or type(observed) not in (int, float) or not math.isfinite(value) or not math.isclose(value, observed, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError('Claimed evidence differs from computed value')
        if row['metric'] == 'global.' + assessment['objective']:
            covered.add(row['run_id'])
    if covered != set(ids):
        raise ValueError('Cite the decoding objective for every calibration baseline; assignment alone cannot justify magnitude tuning')
    if require_decoder:
        from .decoder_diagnostics import MAGNITUDE_METRICS
        cited = {row['run_id'] for row in evidence if row['metric'] in MAGNITUDE_METRICS}
        if cited != set(ids) or not all(report.get('decoder', {}).get('equivalence_verified') for report in reports.values()):
            raise ValueError('Magnitude proposals require verified decoder replay and magnitude-band evidence for every calibration baseline')
    return {**assessment, 'diagnostic_receipts': identities,
            'verification': 'Evidence identities and values checked; causal hypothesis remains a proposal'}
