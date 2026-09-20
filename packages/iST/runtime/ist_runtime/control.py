"""Small persistent Slurm interface; numerical work lives in worker.py."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time


def sha256(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def write_new(path, value):
    with Path(path).open('x') as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write('\n')


def site_config(route=None):
    path = Path(os.environ.get('IST_AGENT_SITE_FILE', '.local/agent-site.json')).resolve()
    site = json.loads(path.read_text())
    if site.get('version') != 1:
        raise ValueError('Unsupported site configuration')
    if os.environ.get('IST_WORKSPACE'):
        from . import workspace
        spec = workspace.specification()
        bound = workspace.route_for(spec) if spec else None
        if route and bound and route != bound:
            raise ValueError('Requested route differs from this workspace assay')
        route = route or bound
    route = route or 'merfish-pipefish'
    if route not in ('merfish-pipefish', 'starmap-pystar'):
        raise ValueError('Unsupported analysis route')
    if route != 'merfish-pipefish':
        settings = site.get('routes', {}).get(route)
        if not settings:
            raise ValueError('Route is not configured at this site: ' + route)
        site.update(settings)
        site['route'] = route
    if os.environ.get('IST_WORKSPACE'):
        from .workspace import bind_site
        site = bind_site(site)
    elif 'runs_root' not in site:
        raise ValueError('Run ist from an experiment directory, or configure an explicit runs_root')
    for key in ('dataset_root', 'runs_root', 'pipeline_root', 'numerical_python'):
        value = Path(site[key]).expanduser()
        if not value.is_absolute():
            raise ValueError(f'{key} must be an absolute path')
        # A venv executable may be a symlink; resolving it selects the base Python.
        site[key] = str(value if key == 'numerical_python' else value.resolve())
    data, runs = Path(site['dataset_root']), Path(site['runs_root'])
    if runs.is_relative_to(data) or data.is_relative_to(runs):
        raise ValueError('Run outputs must be separate from source inputs')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', site['partition']):
        raise ValueError('Invalid Slurm partition')
    for key, default, maximum in (('slurm_cpus', 4, 128), ('slurm_memory_gb', 12, 512)):
        value = site.get(key, default)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f'Invalid {key}')
        site[key] = value
    site['site_file'] = str(path)
    return site


def run_directory(site, run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', run_id):
        raise ValueError('Run IDs must contain 1-64 lowercase letters, digits, underscores or hyphens')
    root = Path(site['runs_root']).resolve()
    result = (root / run_id).resolve()
    if not result.is_relative_to(root):
        raise ValueError('Run path escapes the configured output tree')
    return result


def enforce_agent_role(action, args, site):
    """Processing may operate a frozen example, never enter its tuning controller."""
    role = os.environ.get('IST_AGENT_ROLE', 'building')
    if role not in ('building', 'optimizing', 'processing'):
        raise ValueError('Unknown iST agent role: ' + role)
    if role != 'processing' or action != 'submit':
        return
    allowed = {'stage', 'run_id', 'sample_action'}
    if any(value is not None for key, value in args.items() if key not in allowed):
        raise ValueError('Processing cannot change inputs, methods or parameters; use building or optimizing')
    stage, sample_action = args.get('stage'), args.get('sample_action')
    if stage == 'delivery' and sample_action is None:
        return
    if stage != 'sample' or sample_action not in (None, 'advance'):
        raise ValueError('Processing only advances a released sample or publishes delivery')
    directory = run_directory(site, args.get('run_id'))
    if not (directory / 'release.json').is_file():
        raise ValueError('Processing needs a frozen sample release; finish calibration/selection in optimizing')


def acquisition(site, fov=None):
    if site.get('route') == 'starmap-pystar':
        from .starmap import inspect_acquisition
        return inspect_acquisition(site, fov)
    root = Path(site['dataset_root'])
    metadata = json.loads((root / 'merfish_metadata.json').read_text())
    if [metadata[k] for k in ('fov_count', 'round_count', 'channel_count', 'zplane_count')] != [3, 8, 2, 1]:
        raise ValueError('This route is qualified only for the collected PIPEFISH MERFISH example')
    codebook = json.loads((root / 'codebook.json').read_text())['mappings']
    targets = [code['target'] for code in codebook]
    if len(targets) != 140 or len(set(targets)) != 140:
        raise ValueError('Unexpected MERFISH codebook')
    files = [root / 'merfish_metadata.json', root / 'codebook.json']
    for index in range(3) if fov is None else [fov]:
        files += [root / 'raw_images' / f'primary_images-fov_{index:03d}-Z0-H{rnd}-C{ch}.tiff'
                  for rnd in range(8) for ch in range(2)]
        files.append(root / 'raw_images' / f'nuclei-fov_{index:03d}-Z0-H0-C0.tiff')
    identity = [{'path': str(p.relative_to(root)), 'bytes': p.stat().st_size, 'sha256': sha256(p)} for p in files]
    return {'dataset': 'pipefish-merfish', 'assay': 'MERFISH', 'fovs': [0, 1, 2],
            'rounds': 8, 'readout_channels': 2, 'z_planes': 1,
            'targets': len(targets), 'blank_targets': sum(t.lower().startswith('blank') for t in targets),
            'files': identity, 'coordinate_frame': 'FOV-local pixels; native physical geometry unqualified',
            'registration': 'Not estimated: only one nuclei image per FOV and no independent round fiducials',
            'processing_history': 'Author-reformatted inputs; prior registration is not established'}


def check_pipeline(site):
    root = Path(site['pipeline_root'])
    head = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if head != site['pipeline_commit']:
        raise ValueError('Pipeline checkout differs from the configured revision')
    if subprocess.run(['git', '-C', str(root), 'diff', '--quiet', 'HEAD']).returncode:
        raise ValueError('Pipeline tracked sources are modified')
    return head


@contextmanager
def run_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def submit(site, run_id, fov=None, magnitude_threshold=None, parent_run_id=None, spot_threshold=None,
           stage='analysis', method=None, parameters=None, sample_context=None):
    if stage == 'diagnostics':
        if any(value is not None for value in (fov, magnitude_threshold, spot_threshold, method)):
            raise ValueError('Diagnostics inherit their parent; omit FOV, method and parameter overrides')
        from . import diagnostics
        return diagnostics.submit(site, run_id, parent_run_id, parameters)
    if stage == 'segmentation':
        if magnitude_threshold is not None or spot_threshold is not None:
            raise ValueError('Segmentation reuses decoded transcripts; detection thresholds do not apply')
        from .segmentation import submit_segmentation
        return submit_segmentation(site, run_id, parent_run_id, method, parameters, fov)
    if stage != 'analysis' or method is not None or parameters is not None:
        raise ValueError('Method/parameters require stage=segmentation')
    starmap = site.get('route') == 'starmap-pystar'
    if starmap:
        if type(fov) is not int or fov != 1:
            raise ValueError('STARmap example has source FOV 1 only')
        if magnitude_threshold is not None or parent_run_id is not None:
            raise ValueError('STARmap does not accept MERFISH magnitude thresholds or preprocessing reuse')
        spot_threshold = 0.1 if spot_threshold is None else spot_threshold
        if not math.isfinite(spot_threshold) or not 0 < spot_threshold <= 1:
            raise ValueError('Spot threshold must be finite and in (0, 1]')
    else:
        if spot_threshold is not None:
            raise ValueError('spot_threshold is only supported by starmap-pystar')
        if type(fov) is not int or fov not in (0, 1, 2):
            raise ValueError('Choose source FOV 0, 1 or 2')
        magnitude_threshold = 0.01 if magnitude_threshold is None else magnitude_threshold
        if not math.isfinite(magnitude_threshold) or not 0 < magnitude_threshold < 1:
            raise ValueError('Magnitude threshold must be finite and in (0, 1); the native CLI changes units at 1')
    if parent_run_id == run_id:
        raise ValueError('A run cannot be its own parent')
    run_directory(site, run_id)  # Validate before reading inputs.
    inputs = acquisition(site, fov)
    pipeline_commit = check_pipeline(site)
    code_root = Path(__file__).parent
    names = ('starmap_worker.py', 'starmap.py', 'starmap_qc.py', 'coordinates.py', 'worker.py', 'qc.py') if starmap else ('worker.py', 'qc.py')
    code_hashes = {name: sha256(code_root / name) for name in names}
    intent = {'run_id': run_id, 'source_fov': fov, 'magnitude_threshold': magnitude_threshold,
              'parent_run_id': parent_run_id, 'inputs': inputs, 'pipeline_commit': pipeline_commit,
              'worker_sources': code_hashes, 'numerical_python': site['numerical_python']}
    if starmap:
        intent.pop('magnitude_threshold')
        intent.update(route='starmap-pystar', spot_threshold=spot_threshold)
    if sample_context is not None:
        intent['sample_context'] = sample_context
    return launch(site, intent, 'starmap_worker.py' if starmap else 'worker.py')


def launch(site, intent, worker, parent=None):
    """Persist one immutable worker bundle and submit it exactly once."""
    run_id = intent['run_id']
    directory = run_directory(site, run_id)
    code_root = Path(__file__).parent
    code_hashes = intent['worker_sources']
    with run_lock(directory):
        request_path = directory / 'request.json'
        if request_path.exists():
            existing = json.loads(request_path.read_text())
            if existing['intent'] != intent:
                raise ValueError('Run ID already names a different request; use a new run ID')
            return {**status(site, run_id), 'reused_existing_run': True}
        parent_run_id = intent.get('parent_run_id')
        if parent is None and parent_run_id:
            parent_dir = run_directory(site, parent_run_id)
            parent = collect(site, parent_run_id)
            old = json.loads((parent_dir / 'request.json').read_text())['intent']
            for key in ('source_fov', 'inputs', 'pipeline_commit', 'worker_sources', 'numerical_python'):
                if old[key] != intent[key]:
                    raise ValueError(f'Parent preprocessing is incompatible: {key}')
            parent = {'run_id': parent_run_id, 'directory': str(parent_dir),
                      'receipt_sha256': sha256(parent_dir / 'receipt.json')}
        (directory / 'code').mkdir()
        for name in code_hashes:
            shutil.copyfile(code_root / name, directory / 'code' / name)
            (directory / 'code' / name).chmod(0o444)
        request = {'version': 1, 'intent': intent, 'site': site, 'parent': parent,
                   'created_at': datetime.now(timezone.utc).isoformat()}
        write_new(request_path, request)
        request_path.chmod(0o444)
        command = ['/usr/bin/time', '-v', '-o', str(directory / 'resource-usage.txt'),
                   site['numerical_python'], str(directory / 'code' / worker), str(request_path)]
        script = '#!/bin/bash\nset -euo pipefail\n'
        script += 'export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg\n'
        script += 'export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1\n'
        script += 'exec ' + shlex.join(command) + '\n'
        with (directory / 'job.sh').open('x') as handle:
            handle.write(script)
        args = ['sbatch', '--parsable', '--job-name=ist-' + run_id, '--partition=' + site['partition'],
                '--cpus-per-task=' + str(site.get('slurm_cpus', 4)),
                '--mem=' + str(site.get('slurm_memory_gb', 12)) + 'G',
                '--time=01:00:00', '--chdir=' + str(directory),
                '--output=' + str(directory / 'slurm.out'), '--error=' + str(directory / 'slurm.err'),
                str(directory / 'job.sh')]
        try:
            result = subprocess.run(args, text=True, capture_output=True, timeout=45)
            (directory / 'submission.stdout').write_text(result.stdout)
            (directory / 'submission.stderr').write_text(result.stderr)
            if result.returncode or not re.fullmatch(r'\d+(;[^\s]+)?', result.stdout.strip()):
                raise RuntimeError('Slurm did not return a valid job ID; inspect submission logs before retrying')
            job_id = result.stdout.strip().split(';')[0]
            write_new(directory / 'job.json', {'job_id': job_id, 'command': args})
        except Exception as exc:
            write_new(directory / 'submission-uncertain.json', {'error': str(exc)})
            raise
    return {'run_id': run_id, 'job_id': job_id, 'workflow_state': 'submitted',
            'run_directory': str(directory), 'reused_existing_run': False}


def status(site, run_id, wait_seconds=20):
    if type(wait_seconds) is not int or not 0 <= wait_seconds <= 20:
        raise ValueError('wait_seconds must be an integer from 0 to 20')
    directory = run_directory(site, run_id)
    if not (directory / 'request.json').exists():
        raise ValueError('Unknown run ID')
    # Wait on the durable receipt, not repeated scheduler queries. The two
    # scheduler timeouts below leave this call within the 60-second tool limit.
    deadline = time.monotonic() + wait_seconds
    while (directory / 'job.json').exists() and not (directory / 'receipt.json').exists():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(1, remaining))
    result = {'run_id': run_id, 'run_directory': str(directory),
              'request_file': str(directory / 'request.json'),
              'receipt_file': str(directory / 'receipt.json') if (directory / 'receipt.json').exists() else None,
              'log_files': [str(p) for p in sorted(directory.iterdir())
                            if p.is_file() and p.suffix in ('.log', '.out', '.err', '.stderr', '.stdout')]}
    if (directory / 'receipt.json').exists():
        receipt = json.loads((directory / 'receipt.json').read_text())
        result['workflow_state'] = receipt['status']
        result['error'] = receipt.get('error')
    elif (directory / 'state.json').exists():
        result['workflow_state'] = json.loads((directory / 'state.json').read_text())['stage']
    else:
        result['workflow_state'] = 'submitted'
    if not (directory / 'job.json').exists():
        return {**result, 'workflow_state': 'submission_unknown',
                'instruction': 'Inspect submission logs and scheduler before resubmitting; no job was replayed'}
    job_id = json.loads((directory / 'job.json').read_text())['job_id']
    result['job_id'] = job_id
    query = subprocess.run(['squeue', '-j', job_id, '-h', '-o', '%T'], text=True, capture_output=True, timeout=15)
    state = query.stdout.strip()
    if not state:
        query = subprocess.run(['sacct', '-j', job_id, '-n', '-X', '-P', '-o', 'State'],
                               text=True, capture_output=True, timeout=15)
        state = query.stdout.strip().splitlines()[0] if query.stdout.strip() else 'UNKNOWN'
    result['scheduler_state'] = state.split('|')[0]
    return result


def collect(site, run_id):
    directory = run_directory(site, run_id)
    if not (directory / 'receipt.json').exists():
        raise ValueError('No completed receipt yet; use ist_status')
    receipt = json.loads((directory / 'receipt.json').read_text())
    if receipt['status'] != 'passed':
        raise ValueError('Run failed: ' + receipt.get('error', 'inspect logs'))
    if sha256(directory / 'request.json') != receipt['request_sha256']:
        raise ValueError('Run request differs from its completed receipt')
    for row in receipt['outputs']:
        path = (directory / row['path']).resolve()
        if not path.is_relative_to(directory) or sha256(path) != row['sha256']:
            raise ValueError('Output artifact differs from its completed receipt')
    return {'run_id': run_id, 'run_directory': str(directory), 'status': receipt['status'],
            'qc': receipt['qc'], 'outputs': receipt['outputs'], 'limitations': receipt['limitations']}


def compare(site, baseline, candidate):
    left, right = collect(site, baseline), collect(site, candidate)
    a = json.loads((run_directory(site, baseline) / 'request.json').read_text())['intent']
    b = json.loads((run_directory(site, candidate) / 'request.json').read_text())['intent']
    if b.get('stage') == 'segmentation':
        from .segmentation import compare_segmentation
        return compare_segmentation(site, left, right, a, b)
    if a.get('route', 'merfish-pipefish') != b.get('route', 'merfish-pipefish'):
        raise ValueError('Runs are not comparable: analysis route')
    for key in ('source_fov', 'inputs', 'pipeline_commit', 'worker_sources', 'numerical_python'):
        if a[key] != b[key]:
            raise ValueError('Runs are not comparable: ' + key)
    environments = [json.loads((run_directory(site, rid) / 'receipt.json').read_text())['environment']
                    for rid in (baseline, candidate)]
    if environments[0] != environments[1]:
        raise ValueError('Runs are not comparable: numerical environment')
    q0, q1 = left['qc'], right['qc']
    retention = q1['gene_transcripts'] / q0['gene_transcripts'] if q0['gene_transcripts'] else None
    if a.get('route') == 'starmap-pystar':
        return {'baseline': baseline, 'candidate': candidate, 'baseline_qc': q0, 'candidate_qc': q1,
                'gene_retention': retention, 'candidate_selected': False,
                'decision': 'review_required',
                'criterion': 'No validated automatic promotion criterion for this STARmap example',
                'limitation': 'All 64 CC-anchored codewords are genes; pattern rejection is not a blank-control FDR estimate'}
    proxy0, proxy1 = q0['normalized_blank_ratio'], q1['normalized_blank_ratio']
    accepted = retention is not None and retention >= 0.9 and proxy0 is not None and proxy0 > 0 and proxy1 is not None and proxy1 <= 0.8 * proxy0
    return {'baseline': baseline, 'candidate': candidate, 'baseline_qc': q0, 'candidate_qc': q1,
            'gene_retention': retention, 'candidate_selected': accepted,
            'decision': 'candidate' if accepted else 'retain_baseline_pending_evidence',
            'criterion': 'Exploratory: retain >=90% gene calls and reduce normalized blank ratio >=20%',
            'limitation': 'Blank ratio is a control proxy, not calibrated FDR or biological accuracy; same-FOV comparison'}
