"""Bind one user workspace to a qualified acquisition and immutable attempts."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

from . import control

EXAMPLES = {
    'MERFISH': {'route': 'merfish-pipefish', 'id': 'merfish-u2os-sample-001',
                'prefix': 'u2os-sample', 'codebook': 'codebook.json'},
    'STARmap PLUS': {'route': 'starmap-pystar', 'id': 'starmap-plus-roi-001',
                    'prefix': 'starmap-roi', 'codebook': 'source/genes.csv'},
}


def route_for(spec):
    return EXAMPLES[spec['assay']]['route']


def root():
    value = Path(os.environ['IST_WORKSPACE']).expanduser()
    if not value.is_absolute() or not value.is_dir():
        raise ValueError('IST_WORKSPACE must be an existing absolute directory')
    value = value.resolve()
    if (value / '.ist').is_symlink():
        raise ValueError('The workspace .ist directory must not be a symlink')
    for name in ('runs', 'releases', 'sessions', 'cache'):
        if (value / '.ist' / name).is_symlink():
            raise ValueError('Workspace storage directories must not be symlinks')
    return value


def atomic(path, text):
    path = Path(path)
    temporary = path.with_name('.' + path.name + '-' + uuid.uuid4().hex)
    try:
        with temporary.open('x') as handle:
            handle.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def save_state(value):
    atomic(root() / '.ist/state.json', json.dumps(value, indent=2) + '\n')


def state():
    path = root() / '.ist/state.json'
    return json.loads(path.read_text()) if path.exists() else {}


def specification():
    import yaml
    path = root() / 'experiment.yaml'
    if not path.exists():
        return None
    value = yaml.safe_load(path.read_text())
    fields = {'version', 'id', 'assay', 'dataset_root', 'codebook_path', 'goal', 'options'}
    if not isinstance(value, dict) or set(value) - {'coordinates'} != fields or value['version'] != 1:
        raise ValueError('Invalid experiment.yaml fields or version')
    if value['assay'] not in EXAMPLES or value['id'] != EXAMPLES[value['assay']]['id']:
        raise ValueError('Workspace input must be a qualified MERFISH or STARmap PLUS example')
    for key in ('dataset_root', 'codebook_path', 'goal'):
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError('Missing experiment ' + key)
    return value


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def input_path(value):
    path = Path(value).expanduser()
    return (path if path.is_absolute() else root() / path).resolve()


def bind_site(site):
    """Workspace outputs cannot fall back to another experiment's run IDs."""
    site = dict(site)
    site['workspace_root'] = str(root())
    site['runs_root'] = str(root() / '.ist/runs')
    spec = specification()
    if spec:
        site['dataset_root'] = str(input_path(spec['dataset_root']))
    return site


def active_run(run_id=None, *, writing=False):
    current = state()
    if writing and current and identity(specification()) != current['specification_sha256']:
        raise ValueError('experiment.yaml changed; create a new sample attempt before advancing')
    if writing and run_id and run_id != current.get('sample_id'):
        raise ValueError('Workspace writes target the current sample attempt only')
    result = run_id or current.get('sample_id')
    if not result:
        raise ValueError('No sample yet; supply dataset_root and goal with sample_action=create')
    return result


def inspect(site):
    from . import sample
    current, spec = state(), specification()
    result = {'workspace': str(root()), 'experiment': spec, 'sample_id': current.get('sample_id'),
              'supported_input': 'Collected MERFISH U2-OS bundle (3 FOVs) or STARmap PLUS bundle (one 3D ROI)',
              'required': [] if spec else ['dataset_root', 'goal'],
              'instruction': 'Use ist_submit(stage=sample, sample_action=create) with input paths and goal; IDs are automatic'}
    result['agent'] = os.environ.get('IST_AGENT_ROLE', 'building')
    if result['agent'] == 'processing':
        result['required'] = [] if current else ['selected pipeline or existing example release']
        result['instruction'] = ('Inspect an existing sample; advance only after a frozen release, or publish delivery. '
                                 'Use optimizing for calibration/selection. Other native pipelines support contract inspection only.')
    if current:
        result['specification_changed'] = identity(spec) != current['specification_sha256']
        directory = control.run_directory(site, current['sample_id'])
        result['sample'] = sample.status(site, current['sample_id']) if (directory / 'sample.json').exists() else {'phase': 'not_started'}
    if site.get('route') == 'starmap-pystar':
        from .segmentation import method_contract
        result['segmentation'] = method_contract()
    return result


def prepare(site, dataset_root=None, codebook_path=None, goal=None, options=None, restart=False):
    """Record intent before submitting; repeating create resumes the same attempt."""
    import yaml
    from . import sample
    directory = root() / '.ist'
    directory.mkdir(exist_ok=True)
    with control.run_lock(directory):
        assay = next(name for name, item in EXAMPLES.items() if item['route'] == site.get('route', 'merfish-pipefish'))
        example = EXAMPLES[assay]
        spec = specification() or {'version': 1, 'id': example['id'], 'assay': assay,
                                   'dataset_root': '', 'codebook_path': '', 'goal': '', 'options': {}}
        if spec['assay'] != assay:
            raise ValueError('Workspace assay differs from the execution route')
        if dataset_root is not None:
            data = input_path(dataset_root)
            if data.name == ('images' if assay == 'STARmap PLUS' else 'raw_images'):
                data = data.parent
            spec['dataset_root'] = str(data)
            if codebook_path is None:
                spec['codebook_path'] = str(data / example['codebook'])
        if codebook_path is not None:
            spec['codebook_path'] = str(input_path(codebook_path))
        if goal is not None:
            spec['goal'] = goal
        if options is not None:
            spec['options'] = options
        if not spec['dataset_root'] or not isinstance(spec['goal'], str) or not spec['goal'].strip():
            raise ValueError('Provide dataset_root and the analysis goal before creating a sample')
        configured = sample.options_for(site, spec['options'])
        data = input_path(spec['dataset_root'])
        if directory.is_relative_to(data) or data.is_relative_to(directory):
            raise ValueError('Keep source inputs separate from the workspace .ist directory')
        codebook = input_path(spec['codebook_path'] or str(data / example['codebook']))
        if control.sha256(codebook) != control.sha256(data / example['codebook']):
            raise ValueError('The codebook must match the supplied bundle; no replacement is inferred')
        spec.update(dataset_root=str(data), codebook_path=str(codebook))
        site = {**site, 'dataset_root': str(data), 'runs_root': str(directory / 'runs')}
        observed = control.acquisition(site)
        if assay == 'MERFISH' and configured['calibration_count'] + configured['validation_count'] >= len(observed['fovs']):
            raise ValueError('Keep separate calibration, validation and production FOVs')
        # Qualification remains tied to the collected images, chemistry and metadata.
        machine = json.loads(Path(site['site_file']).read_text())
        binding = machine if assay == 'MERFISH' else machine['routes'][example['route']]
        reference = control.acquisition({**site, 'dataset_root': binding['dataset_root']})
        if observed != reference:
            raise ValueError('Inputs differ from the qualified example; general intake is not yet supported')
        if assay == 'STARmap PLUS':
            coordinates = {'axes': 'ZYX', 'shape': observed['shape_zyx'], 'crop': observed['crop'],
                           'frame': observed['coordinate_frame'],
                           'physical_scale': 'Source ImageJ TIFF metadata; verified and recorded by the numerical worker'}
            if 'coordinates' in spec and spec['coordinates'] != coordinates:
                raise ValueError('Coordinate overrides differ from the qualified source; no rescaling is inferred')
            spec['coordinates'] = coordinates
        elif 'coordinates' in spec:
            raise ValueError('MERFISH geometry overrides are not supported')
        current = state()
        changed = current.get('specification_sha256') != identity(spec)
        if current and not restart and not changed:
            return site, current['sample_id'], spec['options']
        revision = current.get('revision', 0) + 1
        if revision > 999:
            raise ValueError('Workspace attempt range exhausted')
        sample_id = f'{example["prefix"]}-{revision:03d}'
        attempt = directory / 'runs' / sample_id
        attempt.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True)
        snapshot = attempt / 'experiment.yaml'
        if snapshot.exists() and snapshot.read_text() != text:
            raise ValueError('Existing attempt has a different specification')
        if not snapshot.exists():
            with snapshot.open('x') as handle:
                handle.write(text)
        code = attempt / 'code'
        code.mkdir(exist_ok=True)
        for name in sample.sources_for(site):
            source, target = Path(__file__).parent / name, code / name
            if target.exists() and control.sha256(source) != control.sha256(target):
                raise ValueError('Existing attempt has different execution code')
            if not target.exists():
                shutil.copyfile(source, target)
        atomic(root() / 'experiment.yaml', text)
        save_state({'sample_id': sample_id, 'revision': revision, 'specification_sha256': identity(spec)})
        return site, sample_id, spec['options']
