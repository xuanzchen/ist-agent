"""Numerical survey and FOV-local sample export in the existing isolated env."""
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time
import traceback

from worker import digest, save, update_state


def choose_fovs(rows, calibration_count, validation_count):
    """Deterministic medoid then farthest-point coverage, using image features only."""
    import numpy as np
    rows = sorted(rows, key=lambda row: row['fov'])
    if calibration_count < 1 or validation_count < 1 or calibration_count + validation_count >= len(rows):
        raise ValueError('Need disjoint calibration, validation and production FOVs')
    features = ('background', 'contrast', 'bright_fraction', 'nuclei_foreground_fraction')
    values = np.array([[row[key] for key in features] for row in rows], dtype=float)
    if not np.isfinite(values).all() or len({row['fov'] for row in rows}) != len(rows):
        raise ValueError('Invalid or duplicate FOV survey features')
    span = np.ptp(values, axis=0)
    scaled = (values - np.median(values, axis=0)) / np.where(span > 0, span, 1)
    distances = np.sqrt(((scaled[:, None] - scaled[None, :]) ** 2).sum(axis=2))
    selected = [int(np.argmin(distances.sum(axis=1)))]
    while len(selected) < calibration_count + validation_count:
        remaining = [i for i in range(len(rows)) if i not in selected]
        selected.append(max(remaining, key=lambda i: float(distances[i, selected].min())))
    return {'calibration': [rows[i]['fov'] for i in selected[:calibration_count]],
            'validation': [rows[i]['fov'] for i in selected[calibration_count:]],
            'production': [row['fov'] for i, row in enumerate(rows) if i not in selected]}


def survey(root, data, intent):
    import numpy as np
    import pandas as pd
    from skimage.filters import threshold_otsu
    import tifffile
    rows = []
    for fov in intent['inputs']['fovs']:
        metrics = []
        for rnd in range(8):
            for channel in range(2):
                image = tifffile.imread(data / 'raw_images' / f'primary_images-fov_{fov:03d}-Z0-H{rnd}-C{channel}.tiff')
                if image.shape != (2048, 2048) or not np.issubdtype(image.dtype, np.integer):
                    raise ValueError('Survey requires the qualified 2D MERFISH fixture')
                pixels = image[::8, ::8].astype(float)
                p50, p99 = np.percentile(pixels, [50, 99])
                mad = np.median(np.abs(pixels - p50))
                metrics.append([p50, p99 - p50, np.mean(pixels > p50 + 6 * max(float(mad), 1)),
                                np.mean(pixels == np.iinfo(image.dtype).max)])
        nuclei = tifffile.imread(data / 'raw_images' / f'nuclei-fov_{fov:03d}-Z0-H0-C0.tiff')[::8, ::8]
        background, contrast, bright, saturation = np.median(metrics, axis=0)
        rows.append({'fov': fov, 'background': float(background), 'contrast': float(contrast),
                     'bright_fraction': float(bright), 'saturated_fraction': float(saturation),
                     'nuclei_foreground_fraction': float(np.mean(nuclei > threshold_otsu(nuclei)))})
    split = choose_fovs(rows, intent['options']['calibration_count'], intent['options']['validation_count'])
    output = root / 'outputs'
    output.mkdir()
    pd.DataFrame(rows).to_csv(output / 'fov-survey.csv', index=False)
    save(output / 'survey.json', {'features': rows, 'split': split,
         'method': 'Stride-8 pixels from every readout; median feature summaries, range scaling, medoid then farthest-point coverage',
         'interpretation': 'Image appearance proxies, not tissue/cell annotations or independent evaluation',
         'selection_uses_decoded_results': False, 'limits': intent['limitations']})
    return {'fovs': len(rows), 'split': split, 'source_readout_frames': len(rows) * 16}


def export_sample(root, intent):
    import anndata
    import numpy as np
    import pandas as pd
    from scipy import sparse
    from qc import count_assigned
    matrices, observations, tables, fov_qc = [], [], [], []
    genes = None
    for child in intent['children']:
        directory = Path(child['directory'])
        receipt = json.loads((directory / 'receipt.json').read_text())
        if digest(directory / 'receipt.json') != child['receipt_sha256'] or receipt['status'] != 'passed':
            raise ValueError('Selected child receipt changed or failed')
        if digest(directory / 'request.json') != receipt['request_sha256']:
            raise ValueError('Selected child request changed')
        for row in receipt['outputs']:
            path = (directory / row['path']).resolve()
            if not path.is_relative_to(directory) or digest(path) != row['sha256']:
                raise ValueError('Selected child artifact changed')
        adata = anndata.read_h5ad(directory / 'outputs/counts.h5ad')
        table = pd.read_csv(directory / 'outputs/transcripts.csv')
        current_genes = list(adata.var_names)
        if genes is None:
            genes = current_genes
        if genes != current_genes or not (table.source_fov == child['fov']).all():
            raise ValueError('Gene identity or source FOV differs across outputs')
        independent, _ = count_assigned(table, adata.obs.mask_label.to_numpy(), genes)
        if adata.X.dtype != np.int64 or (independent != adata.X).nnz:
            raise ValueError('Sample aggregation failed independent molecule recount')
        if not (adata.obs.source_fov == child['fov']).all():
            raise ValueError('Cell metadata differs from selected source FOV')
        matrices.append(adata.X)
        obs = adata.obs.copy()
        obs['run_id'] = child['run_id']
        observations.append(obs)
        table['transcript_id'] = [f'fov{child["fov"]}:row{i}' for i in range(len(table))]
        table['run_id'] = child['run_id']
        tables.append(table)
        q = receipt['qc']
        flags = [key for key in ('gene_transcripts', 'cells', 'assigned_gene_transcripts') if q[key] == 0]
        fov_qc.append({'fov': child['fov'], 'run_id': child['run_id'],
                       **{k: q[k] for k in ('gene_transcripts', 'blank_transcripts', 'cells', 'count_sum',
                                            'gene_assignment_fraction', 'normalized_blank_ratio')},
                       'review_flags': ','.join('zero_' + key for key in flags)})
    output = root / 'outputs'
    output.mkdir()
    obs = pd.concat(observations)
    merged = pd.concat(tables, ignore_index=True)
    if not obs.index.is_unique or not merged.transcript_id.is_unique:
        raise ValueError('Sample cell or molecule IDs are not unique')
    adata = anndata.AnnData(X=sparse.vstack(matrices, format='csr'), obs=obs, var=pd.DataFrame(index=genes))
    adata.uns['sample_id'] = intent['sample_id']
    adata.uns['coordinate_frame'] = 'FOV-local pixels; source_fov required; no stitched coordinates or overlap deduplication'
    adata.uns['configuration_id'] = intent['release_sha256']
    adata.uns['magnitude_threshold'] = intent['release']['magnitude_threshold']
    adata.write_h5ad(output / 'counts.h5ad')
    reread = anndata.read_h5ad(output / 'counts.h5ad')
    if not reread.obs_names.equals(adata.obs_names) or not reread.var_names.equals(adata.var_names) or (reread.X != adata.X).nnz:
        raise ValueError('Sample H5AD round trip changed identities/counts')
    merged.to_csv(output / 'transcripts.csv', index=False)
    obs.to_csv(output / 'cells.csv', index_label='cell_key')
    frame = pd.DataFrame(fov_qc)
    frame.to_csv(output / 'fov-qc.csv', index=False)
    qc = {'fovs': len(fov_qc), 'cells': len(obs), 'transcripts': len(merged), 'count_sum': int(adata.X.sum()),
          'count_conservation': True, 'unique_cell_and_transcript_ids': True,
          'flagged_fovs': [row['fov'] for row in fov_qc if row['review_flags']], 'scientific_status': 'review_required'}
    save(output / 'qc.json', qc)
    save(output / 'configuration.json', intent['release'])
    (output / 'report.html').write_text('<!doctype html><meta charset="utf-8"><title>iST sample review</title>'
        '<style>body{font:16px system-ui;max-width:1100px;margin:3rem auto}td,th{padding:.5rem;text-align:left}</style>'
        '<h1>iST sample review</h1><p>Configuration frozen before validation; biological status: review required.</p>'
        '<p>FOV-local outputs. No global mosaic or overlap deduplication. All three example FOVs have prior development exposure.</p>'
        + frame.to_html(index=False, escape=True) + '<p><a href="configuration.json">Configuration and validation</a> · '
        '<a href="counts.h5ad">Counts</a> · <a href="transcripts.csv">Molecules</a> · <a href="fov-qc.csv">FOV QC</a></p>')
    return qc


def main(request_path):
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Sample survey/export requires Slurm')
    request_path = Path(request_path).resolve()
    root = request_path.parent
    request = json.loads(request_path.read_text())
    intent, site = request['intent'], request['site']
    data = Path(site['dataset_root'])
    started = time.monotonic()
    receipt = {'version': 1, 'run_id': intent['run_id'], 'job_id': os.environ['SLURM_JOB_ID'],
               'request_sha256': digest(request_path), 'status': 'failed', 'limitations': intent['limitations'],
               'scientific_status': 'not_biologically_validated'}
    try:
        for row in intent['inputs']['files']:
            if digest(data / row['path']) != row['sha256']:
                raise ValueError('Sample source changed')
        for name, expected in intent['worker_sources'].items():
            if digest(root / 'code' / name) != expected:
                raise ValueError('Sample worker source changed')
        sample = Path(site['runs_root']) / intent['sample_id']
        for filename, key in [('sample.json', 'sample_manifest_sha256'), ('selection.json', 'selection_sha256'), ('release.json', 'release_sha256')]:
            if key in intent and digest(sample / filename) != intent[key]:
                raise ValueError('Sample decision changed: ' + filename)
        receipt['environment'] = {name: importlib.metadata.version(name) for name in ('numpy', 'pandas', 'scipy', 'tifffile', 'anndata', 'scikit-image')}
        update_state(root, intent['stage'])
        qc = survey(root, data, intent) if intent['stage'] == 'sample_survey' else export_sample(root, intent)
        receipt.update(status='passed', qc=qc, outputs=[{'path': str(p.relative_to(root)), 'sha256': digest(p), 'bytes': p.stat().st_size}
                                                     for p in sorted((root / 'outputs').iterdir())])
    except Exception as exc:
        receipt['error'] = f'{type(exc).__name__}: {exc}'
        (root / 'error.log').write_text(traceback.format_exc())
    unchanged = all((data / row['path']).is_file() and digest(data / row['path']) == row['sha256'] for row in intent['inputs']['files'])
    receipt['source_inputs_unchanged'] = unchanged
    if not unchanged:
        receipt.update(status='failed', error='Sample source changed during execution')
    receipt.update(elapsed_seconds=time.monotonic() - started, completed_at=datetime.now(timezone.utc).isoformat())
    save(root / 'receipt.json', receipt)
    update_state(root, receipt['status'])
    print(json.dumps({'run_id': intent['run_id'], 'status': receipt['status'], 'qc': receipt.get('qc')}), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
