"""Execute pinned native PyStar, then explicit PI segmentation/count export."""
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from worker import digest, save, update_state
from starmap import build_config, compile_genes


def verify_sources(data, meta):
    """Check source-to-ROI equality and preserve TIFF-derived scales separately."""
    import numpy as np
    import tifffile
    scales, proofs = [], []
    slices = tuple(slice(*meta['crop'][axis]) for axis in ('z', 'y', 'x'))
    for row in meta['images']:
        r, c = row['round'], row['channel']
        source = [s for s in meta['source_files'] if s['path'].startswith(f'source/round{r}/tile_1/')
                  and s['path'].endswith(f'_ch{c:02d}.tif')]
        if len(source) != 1 or digest(data / source[0]['path']) != source[0]['sha256']:
            raise ValueError('Source stack identity mismatch')
        with tifffile.TiffFile(data / source[0]['path']) as tiff:
            first = tiff.pages[0]
            description = dict(line.split('=', 1) for line in first.description.splitlines() if '=' in line)
            if description.get('unit') != 'micron' or first.tags['ResolutionUnit'].value != 1:
                raise ValueError('Unrecognized ImageJ TIFF physical units')
            xy = []
            for name in ('YResolution', 'XResolution'):
                numerator, denominator = first.tags[name].value
                xy.append(1000 * denominator / numerator)
            spacing = [1000 * float(description['spacing']), *xy]
            if not np.isfinite(spacing).all() or min(spacing) <= 0 or not np.isclose(xy[0], xy[1]):
                raise ValueError('Invalid/anisotropic XY scale metadata')
            scales.append(spacing)
            image = tiff.asarray()
        cropped = tifffile.imread(data / row['path'])
        if image.shape != (30, 3072, 3072) or cropped.dtype != np.uint8 or not np.array_equal(image[slices], cropped):
            raise ValueError('ROI shape/dtype/pixels differ from native source')
        proofs.append({'round': r, 'channel': c, 'source_sha256': source[0]['sha256'], 'pixel_equality': True})
    if not np.allclose(scales, scales[0]):
        raise ValueError('Inconsistent scale metadata across acquired channels/rounds')
    return scales[0], proofs


def main(request_path):
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Numerical execution requires Slurm')
    request_path = Path(request_path).resolve()
    root = request_path.parent
    request = json.loads(request_path.read_text())
    site, intent = request['site'], request['intent']
    data, pipeline = Path(site['dataset_root']), Path(site['pipeline_root'])
    started = time.monotonic()
    receipt = {'version': 1, 'job_id': os.environ['SLURM_JOB_ID'], 'run_id': intent['run_id'],
               'route': 'starmap-pystar', 'request_sha256': digest(request_path), 'status': 'failed',
               'scientific_status': 'not_biologically_validated', 'stages': [],
               'limitations': [*intent['inputs']['limits'], intent['inputs']['processing_history'],
                              'Native PyStar full_fov covers this input ROI, not the original whole FOV',
                              'Author tutorial uses rotation and maximum projection; this route retains native orientation and 3D',
                              'Global and local amplicon registration lacks independent fiducial validation; inspect residuals and crop overlap',
                              'Estimated PI cell territories are not reference cell annotations']}
    try:
        update_state(root, 'input_verification')
        for row in intent['inputs']['files']:
            if digest(data / row['path']) != row['sha256']:
                raise ValueError('Source changed after submission: ' + row['path'])
        for name, expected in intent['worker_sources'].items():
            if digest(root / 'code' / name) != expected:
                raise ValueError('Worker snapshot changed')
        if subprocess.check_output(['git', '-C', str(pipeline), 'rev-parse', 'HEAD'], text=True).strip() != intent['pipeline_commit']:
            raise ValueError('PyStar checkout revision changed')
        if subprocess.run(['git', '-C', str(pipeline), 'diff', '--quiet', 'HEAD']).returncode:
            raise ValueError('PyStar tracked sources changed')
        # Installed package and CLI source must agree; do not merely trust git HEAD.
        import pystar
        installed = Path(pystar.__file__).parent
        mismatches = [str(p.relative_to(pipeline / 'pystar')) for p in (pipeline / 'pystar').rglob('*.py')
                      if not (installed / p.relative_to(pipeline / 'pystar')).is_file()
                      or digest(p) != digest(installed / p.relative_to(pipeline / 'pystar'))]
        if mismatches:
            raise ValueError('Installed PyStar differs from pinned source: ' + str(mismatches))
        receipt['installed_pystar_matches_reference'] = True
        receipt['environment'] = {name: importlib.metadata.version(name) for name in
            ('numpy', 'pandas', 'scipy', 'scikit-image', 'tifffile', 'xarray', 'anndata', 'SimpleITK', 'pydantic', 'dask')}
        receipt['environment']['python'] = sys.version
        with (root / 'environment.txt').open('x') as env_file:
            subprocess.run([sys.executable, '-m', 'pip', 'freeze'], stdout=env_file, check=True)
        meta = json.loads((data / 'acquisition.json').read_text())
        spacing, proofs = verify_sources(data, meta)
        save(root / 'input-verification.json', {'images': proofs, 'spacing_nm_zyx': spacing,
             'scale_status': 'Source ImageJ TIFF metadata; not independently instrument-calibrated'})
        config = build_config(data, root / 'native', intent['spot_threshold'], spacing)
        save(root / 'pystar-config.json', config)
        from pystar.infrastructure import load_config
        from pystar.decoding import Decoder
        cfg = load_config(str(root / 'pystar-config.json'))
        genes = compile_genes(data / 'source/genes.csv')
        decoder = Decoder(cfg)
        if decoder.gene_map != {code: gene for gene, code in genes.items()}:
            raise ValueError('Native codebook compilation differs from independently encoded author CSV')
        save(root / 'codebook-verification.json', {'gene_to_zero_based_colors': genes, 'native_equality': True})
        update_state(root, 'native_pystar')
        os.environ['ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS'] = str(site.get('slurm_cpus', 4))
        command = [sys.executable, str(pipeline / 'scripts/batch_pystar.py'), '--config',
                   str(root / 'pystar-config.json'), '--task_id', '1']
        stage_start = time.monotonic()
        with (root / 'pystar.log').open('x') as log:
            result = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT)
        receipt['stages'].append({'stage': 'native_pystar', 'command': command, 'returncode': result.returncode,
                                  'script_sha256': digest(pipeline / 'scripts/batch_pystar.py'),
                                  'elapsed_seconds': time.monotonic() - stage_start})
        if result.returncode:
            raise RuntimeError('Native PyStar failed; inspect pystar.log')
        from pystar.io import load_transform_manifest
        import numpy as np
        transforms = load_transform_manifest(root / 'native', 1)
        registration = []
        for rnd in range(1, 5):
            transform = transforms[rnd]
            shift = np.asarray(transform['global_shift_3d'], dtype=float)
            corr = float(transform['final_corr'])
            if shift.shape != (3,) or not np.isfinite(shift).all() or not np.isfinite(corr):
                raise ValueError('Invalid native registration transform')
            registration.append({'round': rnd, 'shift_zyx_pixels': shift.tolist(), 'final_mip_correlation': corr,
                                 'review_required': bool(corr < 0.5 or np.linalg.norm(shift) > 100)})
        save(root / 'registration.json', {'rounds': registration, 'method': intent['inputs']['registration']})
        update_state(root, 'segmentation_and_qc')
        from starmap_qc import export
        qc = export(root, data, genes, spacing, registration)
        # Include native outputs/config/environment in the integrity-checked collection.
        outputs = []
        for path in sorted(root.rglob('*')):
            if path.is_file() and (path.is_relative_to(root / 'native') or path.is_relative_to(root / 'outputs')
                                   or path.name in ('pystar-config.json', 'input-verification.json',
                                                    'codebook-verification.json', 'registration.json', 'environment.txt')):
                outputs.append({'path': str(path.relative_to(root)), 'bytes': path.stat().st_size, 'sha256': digest(path)})
        receipt.update(status='passed', qc=qc, outputs=outputs, source_to_crop_pixel_equality=True)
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
    print(json.dumps({'run_id': intent['run_id'], 'status': receipt['status'], 'error': receipt.get('error')}))
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
