"""A bounded segmentation stage using the existing job and receipt interface."""
from dataclasses import asdict
import json
import math
from pathlib import Path
import tomllib

from . import control
from .contracts import SegmentationInput


def method_contract():
    path = Path(__file__).resolve().parents[2] / 'methods/segmentation.toml'
    return tomllib.loads(path.read_text())


def resolve_parameters(spec, values):
    values = {} if values is None else values
    if not isinstance(values, dict) or set(values) - set(spec):
        raise ValueError('Unknown segmentation parameters; inspect the method contract')
    result = {}
    for name, rule in spec.items():
        value = values.get(name, rule['default'])
        types = (int,) if rule['type'] == 'integer' else (int, float)
        if type(value) not in types or not math.isfinite(value) or not rule['min'] <= value <= rule['max']:
            raise ValueError(f'Invalid {name}: expected {rule["type"]} in [{rule["min"]}, {rule["max"]}]')
        result[name] = value
    return result


def submit_segmentation(site, run_id, parent_run_id, method, parameters, fov=None):
    control.run_directory(site, run_id)
    if site.get('route') != 'starmap-pystar' or method != 'clustermap':
        raise ValueError('This segmentation stage supports starmap-pystar + clustermap')
    if not parent_run_id or parent_run_id == run_id:
        raise ValueError('A distinct completed STARmap parent_run_id is required')
    if fov is not None and (type(fov) is not int or fov != 1):
        raise ValueError('The parent STARmap fixture has FOV 1')
    method_spec = method_contract()
    parameters = resolve_parameters(method_spec['parameters'], parameters)
    provider = site.get('methods', {}).get(method)
    if not provider:
        raise ValueError('Configure methods.clustermap with pipeline_root, pipeline_commit and numerical_python')
    if provider.get('pipeline_commit') != method_spec['commit']:
        raise ValueError('ClusterMap source does not match the qualified method contract')
    for key in ('pipeline_root', 'numerical_python'):
        if not Path(provider[key]).is_absolute() or not Path(provider[key]).exists():
            raise ValueError('Missing absolute method binding: ' + key)
    execution_site = {**site, **provider}
    control.check_pipeline(execution_site)
    parent_dir = control.run_directory(site, parent_run_id)
    control.collect(site, parent_run_id)
    request = json.loads((parent_dir / 'request.json').read_text())
    previous = request['intent']
    if previous.get('route') != 'starmap-pystar' or previous.get('stage', 'analysis') != 'analysis':
        raise ValueError('Segmentation needs a full STARmap analysis parent')
    artifacts = json.loads((parent_dir / 'receipt.json').read_text())['outputs']
    verified = {row['path']: row['sha256'] for row in artifacts}
    for relative in ('outputs/transcripts.csv', 'codebook-verification.json', 'input-verification.json'):
        if relative not in verified:
            raise ValueError('Parent receipt is missing ' + relative)
    stain_name = 'images/round1/tile_1/image_ch4.tif'
    source_files = {row['path']: row['sha256'] for row in previous['inputs']['files']}
    stain = Path(request['site']['dataset_root']) / stain_name
    if stain_name not in source_files or control.sha256(stain) != source_files[stain_name]:
        raise ValueError('Parent staining image changed')
    paths = {'transcripts': parent_dir / 'outputs/transcripts.csv', 'stain': stain,
             'codebook': parent_dir / 'codebook-verification.json',
             'parent_request': parent_dir / 'request.json', 'parent_receipt': parent_dir / 'receipt.json'}
    files = {name: {'path': str(path), 'sha256': control.sha256(path)} for name, path in paths.items()}
    spacing = json.loads((parent_dir / 'input-verification.json').read_text())['spacing_nm_zyx']
    inputs = SegmentationInput(parent_run_id, previous['inputs']['shape_zyx'],
                               [n / 1000 for n in spacing], previous['inputs']['coordinate_frame'], files)
    code_root = Path(__file__).parent
    names = ('segmentation_worker.py', 'clustermap.py', 'contracts.py', 'coordinates.py', 'worker.py', 'qc.py')
    provider_root = Path(provider['pipeline_root'])
    provider_sources = {str(path.relative_to(provider_root)): control.sha256(path)
                        for path in sorted((provider_root / 'ClusterMap').glob('*.py'))}
    intent = {'run_id': run_id, 'route': 'starmap-pystar', 'stage': 'segmentation',
              'source_fov': previous['source_fov'], 'parent_run_id': parent_run_id,
              'inputs': asdict(inputs), 'method': method_spec, 'parameters': parameters,
              'pipeline_commit': provider['pipeline_commit'], 'provider_sources': provider_sources,
              'worker_sources': {name: control.sha256(code_root / name) for name in names},
              'numerical_python': provider['numerical_python']}
    parent = {'run_id': parent_run_id, 'directory': str(parent_dir),
              'receipt_sha256': files['parent_receipt']['sha256']}
    return control.launch(execution_site, intent, 'segmentation_worker.py', parent)


def compare_segmentation(site, baseline, candidate, a, b):
    if b['parent_run_id'] != baseline['run_id'] or a.get('route') != 'starmap-pystar':
        raise ValueError('Compare this segmentation candidate against its exact analysis parent')
    parent = control.run_directory(site, baseline['run_id'])
    if control.sha256(parent / 'receipt.json') != b['inputs']['files']['parent_receipt']['sha256']:
        raise ValueError('Segmentation parent receipt changed')
    result = control.run_directory(site, candidate['run_id']) / 'outputs/comparison.json'
    if not any(row['path'] == 'outputs/comparison.json' for row in candidate['outputs']):
        raise ValueError('Comparison is missing from the verified candidate receipt')
    return {'baseline': baseline['run_id'], 'candidate': candidate['run_id'],
            'baseline_qc': baseline['qc'], 'candidate_qc': candidate['qc'],
            **json.loads(result.read_text())}
