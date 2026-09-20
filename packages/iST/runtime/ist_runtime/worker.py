"""Execute pinned native PIPEFISH stages in a new scheduler-owned run directory."""

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def save(path, payload):
    with Path(path).open('x') as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write('\n')


def update_state(root, stage):
    pending = root / 'state.pending.json'
    save(pending, {'stage': stage, 'updated_at': datetime.now(timezone.utc).isoformat()})
    pending.replace(root / 'state.json')


def execute_stage(root, pipeline, stage, script, arguments, stages):
    update_state(root, stage)
    # Seed the native CLI without changing its source or mathematical operations.
    seeded_cli = 'import random,runpy,sys,numpy as np; random.seed(0); np.random.seed(0); runpy.run_path(sys.argv.pop(1),run_name="__main__")'
    command = [sys.executable, '-c', seeded_cli, str(pipeline / 'bin' / script), *map(str, arguments)]
    started = time.monotonic()
    record = {'stage': stage, 'command': command, 'script_sha256': digest(pipeline / 'bin' / script)}
    stages.append(record)
    with (root / f'{stage}.log').open('x') as log:
        result = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT)
    record.update(returncode=result.returncode, elapsed_seconds=time.monotonic() - started)
    if result.returncode:
        raise RuntimeError(f'Native {stage} failed with exit code {result.returncode}; inspect {stage}.log and native logs')


def main(request_path):
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Numerical execution requires Slurm')
    request_path = Path(request_path).resolve()
    root = request_path.parent
    request = json.loads(request_path.read_text())
    site, intent = request['site'], request['intent']
    data, pipeline = Path(site['dataset_root']), Path(site['pipeline_root'])
    stages, outputs, intermediate, qc = [], [], [], None
    started = time.monotonic()
    receipt = {'version': 1, 'job_id': os.environ['SLURM_JOB_ID'], 'run_id': intent['run_id'],
               'request_sha256': digest(request_path), 'status': 'failed',
               'scientific_status': 'not_biologically_validated', 'stages': stages,
               'limitations': [intent['inputs']['registration'], intent['inputs']['coordinate_frame'],
                              intent['inputs']['processing_history'],
                              'Automated segmentation is not a reference annotation',
                              'Local host/tool execution does not establish autonomous model performance']}
    try:
        for row in intent['inputs']['files']:
            if digest(data / row['path']) != row['sha256']:
                raise ValueError('Source input changed after submission: ' + row['path'])
        if subprocess.check_output(['git', '-C', str(pipeline), 'rev-parse', 'HEAD'], text=True).strip() != intent['pipeline_commit']:
            raise ValueError('PIPEFISH revision changed after submission')
        if subprocess.run(['git', '-C', str(pipeline), 'diff', '--quiet', 'HEAD']).returncode:
            raise ValueError('PIPEFISH tracked source changed after submission')
        for name, expected in intent['worker_sources'].items():
            if digest(root / 'code' / name) != expected:
                raise ValueError('Worker snapshot differs from request')
        receipt['environment'] = {name: importlib.metadata.version(name) for name in
            ('starfish', 'numpy', 'pandas', 'scipy', 'scikit-image', 'tifffile', 'xarray', 'anndata')}
        receipt['environment']['python'] = sys.version
        receipt['starfish_direct_url'] = json.loads(importlib.metadata.distribution('starfish').read_text('direct_url.json') or '{}')
        metadata = json.loads((data / 'merfish_metadata.json').read_text())
        prefix = ['--tmp-prefix', 'pipeline']
        converted = root / 'tmp/pipeline/2_tx_converted'
        processed = root / 'tmp/pipeline/3_processed'
        decoded = root / 'tmp/pipeline/4_Decoded_pipeline'
        segmented = root / 'tmp/pipeline/5_Segmented/fov_00000'
        parent = request['parent']
        if parent:
            parent_root = Path(parent['directory'])
            if digest(parent_root / 'receipt.json') != parent['receipt_sha256']:
                raise ValueError('Parent receipt changed after submission')
            old = json.loads((parent_root / 'receipt.json').read_text())
            if old['status'] != 'passed' or old['environment'] != receipt['environment']:
                raise ValueError('Parent result or numerical environment is incompatible')
            for row in old['preprocessing_files']:
                if digest(Path(old['preprocessing_root']) / row['path']) != row['sha256']:
                    raise ValueError('Parent preprocessing artifact changed')
            if not old['preprocessing_files']:
                raise ValueError('Parent preprocessing manifest is empty')
            intermediate = old['preprocessing_files']
            converted = Path(old['converted_directory'])
            processed = Path(old['processed_directory'])
            stages.append({'stage': 'preprocessing', 'status': 'reused', 'parent_run_id': parent['run_id']})
        else:
            execute_stage(root, pipeline, 'format', 'spaceTxConverter.py', prefix + [
                '--input-dir', data / 'raw_images', '--codebook-json', data / 'codebook.json',
                '--round-count', 8, '--channel-count', 2, '--zplane-count', 1,
                '--fov-count', 1, '--fov-offset', intent['source_fov'],
                '--file-format', metadata['file_format'], '--file-vars', 'offset_fov', 'zplane', 'round', 'channel',
                '--cache-read-order', 'X', 'Y', '--aux-names', 'nuclei',
                '--aux-file-formats', 'nuclei-fov_{:0>3}-Z0-H0-C0.tiff', '--aux-file-vars', 'offset_fov',
                '--aux-cache-read-order', 'X;Y', '--aux-channel-count', 1,
                '--aux-channel-slope', 1, '--aux-channel-intercept', 0, '--aux-single-round', 'true',
                '--x-pos-locs', '0', '--y-pos-locs', '0', '--z-pos-locs', '0',
                '--x-pos-shape', 2048, '--y-pos-shape', 2048, '--z-pos-shape', 1,
                '--x-pos-voxel', 1, '--y-pos-voxel', 1, '--z-pos-voxel', 1], stages)
            # Verify the adapter did not silently substitute or transpose selected source pixels.
            import numpy as np
            import tifffile
            view = json.loads((converted / 'primary-fov_00000.json').read_text())
            for tile in view['tiles']:
                r, c = tile['indices']['r'], tile['indices']['c']
                original = data / 'raw_images' / f'primary_images-fov_{intent["source_fov"]:03d}-Z0-H{r}-C{c}.tiff'
                if not np.array_equal(tifffile.imread(original), tifffile.imread(converted / tile['file'])):
                    raise ValueError('Native input conversion did not preserve original pixels')
            nuclei_view = json.loads((converted / 'nuclei-fov_00000.json').read_text())
            nuclei_source = data / 'raw_images' / f'nuclei-fov_{intent["source_fov"]:03d}-Z0-H0-C0.tiff'
            if len(view['tiles']) != 16 or len(nuclei_view['tiles']) != 1:
                raise ValueError('Native conversion has unexpected primary/nuclei tile coverage')
            if not np.array_equal(tifffile.imread(nuclei_source), tifffile.imread(converted / nuclei_view['tiles'][0]['file'])):
                raise ValueError('Native nuclei conversion did not preserve original pixels')
            receipt['conversion_pixel_equality'] = {'source_fov': intent['source_fov'],
                'primary_tiles': 16, 'nuclei_tiles': 1, 'all_equal': True}
            save(root / 'registration.json', {'status': 'not_estimated',
                'reason': intent['inputs']['registration'], 'source_fov': intent['source_fov'],
                'native_fov_alias': 'fov_00000', 'coordinate_units': 'pixels',
                'calibration_status': 'SpaceTx coordinates are compatibility values, not measured micrometers'})
            execute_stage(root, pipeline, 'preprocess', 'imgProcessing.py', prefix + [
                '--input-dir', converted, '--high-sigma', metadata['high_sigma'],
                '--decon-iter', metadata['deconvolve_iter'], '--decon-sigma', metadata['deconvolve_sigma'],
                '--low-sigma', metadata['low_sigma'], '--level-method', metadata['level_method'],
                '--rescale', '--n-processes', 4], stages)
        execute_stage(root, pipeline, 'decode', 'starfishDriver.py', prefix + [
            '--exp-loc', processed, '--rescale', '--level-method', metadata['level_method'],
            '--distance-threshold', metadata['decoding']['distance_threshold'],
            '--magnitude-threshold', intent['magnitude_threshold'], '--min-area', 2,
            '--max-area', 9999999, '--n-processes', 4], stages)
        if not (decoded / 'cdf/fov_00000_decoded.cdf').exists():
            raise RuntimeError('Decoder produced no transcript table; inspect native logs before segmentation')
        seg_args = prefix + ['--decoded-loc', decoded, '--exp-loc', processed, '--nuclei-view', 'nuclei']
        for name in ('border_buffer', 'area_thresh', 'thresh_block_size', 'watershed_footprint_size', 'label_exp_size'):
            seg_args.extend(['--' + name.replace('_', '-'), metadata['binary_mask'][name]])
        seg_args += ['--cyto-seg', '--correct-seg']
        execute_stage(root, pipeline, 'segment', 'segmentationDriver.py', seg_args, stages)
        update_state(root, 'qc')
        from qc import export_and_measure
        qc = export_and_measure(root, data, segmented, intent['source_fov'])
        for path in sorted((root / 'outputs').iterdir()):
            outputs.append({'path': str(path.relative_to(root)), 'bytes': path.stat().st_size, 'sha256': digest(path)})
        if not parent:
            for folder in (converted, processed):
                for path in sorted(folder.rglob('*')):
                    if path.is_file() and path.suffix != '.log':
                        intermediate.append({'path': str(path.relative_to(root)), 'sha256': digest(path)})
                        path.chmod(0o444)
        receipt.update(status='passed', converted_directory=str(converted), processed_directory=str(processed),
                       preprocessing_root=old['preprocessing_root'] if parent else str(root),
                       preprocessing_files=intermediate, qc=qc, outputs=outputs)
    except Exception as exc:
        receipt['error'] = f'{type(exc).__name__}: {exc}'
        (root / 'error.log').write_text(traceback.format_exc())
    unchanged = all((data / row['path']).exists() and digest(data / row['path']) == row['sha256'] for row in intent['inputs']['files'])
    receipt['source_inputs_unchanged'] = unchanged
    if not unchanged:
        receipt.update(status='failed', error='Source input identity changed during execution')
    receipt['elapsed_seconds'] = time.monotonic() - started
    receipt['completed_at'] = datetime.now(timezone.utc).isoformat()
    save(root / 'receipt.json', receipt)
    update_state(root, receipt['status'])
    print(json.dumps({'run_id': intent['run_id'], 'status': receipt['status'], 'qc': qc}), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
