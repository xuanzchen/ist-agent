"""Run one native segmentation candidate against immutable decoded transcripts."""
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
from contracts import SegmentationInput


def export(root, table, native, image, genes, inputs, baseline_qc):
    import anndata
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    from sklearn.metrics import adjusted_rand_score
    from qc import count_assigned

    output = root / 'outputs'
    output.mkdir()
    result = table.rename(columns={'cell_id': 'baseline_cell_id', 'nucleus_id': 'baseline_nucleus_id'}).copy()
    result['transcript_id'] = np.arange(len(table))
    result['native_cell_id'] = -1
    result.loc[native.transcript_id, 'native_cell_id'] = native.clustermap.to_numpy(dtype=np.int64)
    # Native 0 is a real group; exported 0 consistently means unassigned.
    result['cell_id'] = result.native_cell_id + 1
    cells = np.sort(result.loc[result.cell_id > 0, 'cell_id'].unique())
    counts, assigned = count_assigned(result, cells, genes)
    independent = pd.crosstab(result.loc[assigned, 'cell_id'], result.loc[assigned, 'target'])
    independent = independent.reindex(index=cells, columns=genes, fill_value=0)
    if not np.array_equal(counts.toarray(), independent.to_numpy()):
        raise ValueError('Independent molecule counts disagree')
    centroids = result.loc[assigned].groupby('cell_id')[['z', 'y', 'x']].mean().reindex(cells)
    centroids['gene_transcripts'] = np.asarray(counts.sum(axis=1)).ravel()
    centroids.to_csv(output / 'cells.csv')
    obs = centroids.copy()
    obs.index = pd.Index([f'clustermap_{label}' for label in cells])
    obs['cell_id'] = cells
    adata = anndata.AnnData(X=counts, obs=obs, var=pd.DataFrame(index=genes))
    adata.uns['coordinate_frame'] = inputs.coordinate_frame
    adata.uns['spacing_um_zyx'] = inputs.spacing_um_zyx
    adata.uns['cell_semantics'] = 'Molecule groups; coordinates are transcript centroids, not membrane boundaries'
    adata.uns['parent_run_id'] = inputs.parent_run_id
    adata.write_h5ad(output / 'counts.h5ad')
    reread = anndata.read_h5ad(output / 'counts.h5ad')
    if reread.X.dtype != np.int64 or (reread.X != counts).nnz or list(reread.var_names) != genes:
        raise ValueError('H5AD round trip changed integer counts or gene identities')
    result.to_csv(output / 'transcripts.csv', index=False)
    native.to_csv(output / 'native_spots.csv', index=False)
    if not result[['z', 'y', 'x']].equals(table[['z', 'y', 'x']]):
        raise ValueError('Export changed original coordinates')
    gene_count = int(result.target.isin(genes).sum())
    qc = {'transcripts': len(result), 'gene_transcripts': gene_count,
          'background_transcripts': len(result) - gene_count, 'cells': len(cells),
          'cell_semantics': 'ClusterMap molecule groups; no cell mask',
          'assigned_gene_transcripts': int(assigned.sum()), 'count_sum': int(counts.sum()),
          'gene_assignment_fraction': float(assigned.sum() / gene_count) if gene_count else None,
          'count_dtype': str(counts.dtype), 'count_conservation': True,
          'transcript_identity_preserved': True, 'original_coordinates_preserved': True}
    before = (table.cell_id > 0) & table.target.isin(genes)
    if int(before.sum()) != baseline_qc['assigned_gene_transcripts']:
        raise ValueError('Baseline table and receipt counts disagree')
    common = before & assigned
    comparison = {'candidate_selected': False, 'decision': 'review_required',
                  'criterion': 'No reference cell annotation; assignment yield and agreement are descriptive',
                  'baseline_assigned': int(before.sum()), 'candidate_assigned': int(assigned.sum()),
                  'common_assigned': int(common.sum()),
                  'assignment_fraction_delta': float((assigned.sum() - before.sum()) / gene_count) if gene_count else None,
                  'adjusted_rand_on_common': float(adjusted_rand_score(
                      table.loc[common, 'cell_id'], result.loc[common, 'cell_id'])) if common.sum() >= 2 else None,
                  'limitation': 'PI-derived territories and ClusterMap groups are estimates; agreement is not accuracy'}
    save(output / 'comparison.json', comparison)
    save(output / 'qc.json', qc)
    fig, axes = plt.subplots(1, 3, figsize=(15, 5), constrained_layout=True)
    for ax, z in zip(axes, np.linspace(0, image.shape[0] - 1, 3, dtype=int)):
        lower, upper = np.percentile(image[z], [1, 99.8])
        ax.imshow(image[z], cmap='gray', vmin=lower, vmax=upper)
        local = result.loc[(result.z - z).abs() <= 1]
        assigned_local = local.loc[local.cell_id > 0]
        ax.scatter(assigned_local.x, assigned_local.y, c=assigned_local.cell_id % 20,
                   cmap='tab20', vmin=0, vmax=19, s=5, alpha=0.8)
        noise = local.loc[local.cell_id == 0]
        ax.scatter(noise.x, noise.y, color='white', marker='x', s=5, alpha=0.4)
        ax.set(title=f'z={z}; molecules within ±1 plane', xlim=(0, image.shape[2]),
               ylim=(image.shape[1], 0), xlabel='x (pixels)', ylabel='y (pixels)')
    fig.suptitle('Raw PI and ClusterMap molecule groups; white crosses unassigned; no cell boundaries')
    fig.savefig(output / 'overlay.png', dpi=140)
    plt.close(fig)
    return qc


def main(request_path):
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Numerical execution requires Slurm')
    request_path = Path(request_path).resolve()
    root = request_path.parent
    request = json.loads(request_path.read_text())
    intent, site = request['intent'], request['site']
    os.environ['NUMBA_CACHE_DIR'] = str(root / 'numba-cache')
    os.environ['MPLBACKEND'] = 'Agg'
    started = time.monotonic()
    receipt = {'version': 1, 'run_id': intent['run_id'], 'job_id': os.environ['SLURM_JOB_ID'],
               'request_sha256': digest(request_path), 'status': 'failed',
               'scientific_status': 'not_biologically_validated', 'limitations': intent['method']['limitations']}
    try:
        inputs = SegmentationInput(**intent['inputs'])
        for row in inputs.files.values():
            if digest(row['path']) != row['sha256']:
                raise ValueError('Parent input changed after submission: ' + row['path'])
        provider = Path(site['pipeline_root'])
        if subprocess.check_output(['git', '-C', str(provider), 'rev-parse', 'HEAD'], text=True).strip() != intent['pipeline_commit']:
            raise ValueError('Native source revision changed')
        if subprocess.run(['git', '-C', str(provider), 'diff', '--quiet', 'HEAD']).returncode:
            raise ValueError('Native tracked source was modified')
        for base, manifest in ((root / 'code', intent['worker_sources']), (provider, intent['provider_sources'])):
            for name, expected in manifest.items():
                if digest(base / name) != expected:
                    raise ValueError('Execution source differs from request: ' + name)
        receipt['environment'] = {name: importlib.metadata.version(name) for name in
            ('numpy', 'pandas', 'scipy', 'scikit-learn', 'scikit-image', 'scanpy', 'anndata', 'numba', 'fastdist', 'tifffile')}
        receipt['environment']['python'] = sys.version
        parent = json.loads(Path(inputs.files['parent_receipt']['path']).read_text())
        receipt['limitations'] = parent['limitations'] + receipt['limitations']
        sys.path.insert(0, str(provider))
        import pandas as pd
        import tifffile
        from clustermap import segment
        table = pd.read_csv(inputs.files['transcripts']['path'], dtype={'barcode': str})
        image = tifffile.imread(inputs.files['stain']['path'])
        genes = list(json.loads(Path(inputs.files['codebook']['path']).read_text())['gene_to_zero_based_colors'])
        inputs.validate_arrays(table, image, genes)
        update_state(root, 'clustermap')
        native = segment(table, image, genes, intent['parameters'])
        receipt['native_module'] = sys.modules['ClusterMap.clustermap'].__file__
        update_state(root, 'qc')
        qc = export(root, table, native, image, genes, inputs, parent['qc'])
        receipt.update(status='passed', qc=qc, outputs=[
            {'path': str(path.relative_to(root)), 'bytes': path.stat().st_size, 'sha256': digest(path)}
            for path in sorted((root / 'outputs').iterdir())])
    except Exception as exc:
        receipt['error'] = f'{type(exc).__name__}: {exc}'
        (root / 'error.log').write_text(traceback.format_exc())
    unchanged = all(Path(row['path']).is_file() and digest(row['path']) == row['sha256']
                    for row in intent['inputs']['files'].values())
    receipt['source_inputs_unchanged'] = unchanged
    if not unchanged:
        receipt.update(status='failed', error='Source input identity changed during execution')
    receipt.update(elapsed_seconds=time.monotonic() - started, completed_at=datetime.now(timezone.utc).isoformat())
    save(root / 'receipt.json', receipt)
    update_state(root, receipt['status'])
    print(json.dumps({'run_id': intent['run_id'], 'status': receipt['status'], 'qc': receipt.get('qc')}), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
