"""Independent assignment/count checks and conservative blank-control summaries."""

import json
from pathlib import Path

import anndata
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import sparse
from skimage.segmentation import find_boundaries
import tifffile


def count_assigned(table, cell_ids, genes):
    """Count each assigned gene call once; blanks remain in the transcript table."""
    valid = table['cell_id'].isin(cell_ids) & table['target'].isin(genes)
    selected = table.loc[valid]
    rows = pd.Index(cell_ids).get_indexer(selected['cell_id'])
    cols = pd.Index(genes).get_indexer(selected['target'])
    counts = sparse.coo_matrix((np.ones(len(rows), dtype=np.int64), (rows, cols)),
                               shape=(len(cell_ids), len(genes))).tocsr()
    if int(counts.sum()) != int(valid.sum()):
        raise ValueError('Count matrix does not conserve assigned gene transcripts')
    return counts, valid


def map_native_assignments(raw_ids, mask, x, y):
    """The pinned author fork preserves regionprops labels for external masks."""
    labels = np.unique(mask)
    labels = labels[labels > 0]
    numeric = pd.to_numeric(raw_ids, errors='raise')
    assigned = numeric.notna().to_numpy()
    indices = numeric[assigned].to_numpy()
    if not (np.isfinite(indices).all() and (indices == np.floor(indices)).all()
            and np.isin(indices, labels).all()):
        raise ValueError('Invalid native mask label')
    mapped = np.zeros(len(raw_ids), dtype=np.int64)
    mapped[assigned] = indices.astype(np.int64)
    if not ((x == np.floor(x)).all() and (y == np.floor(y)).all()):
        raise ValueError('Expected native integer pixel coordinates for label assignment')
    sampled = mask[y.astype(np.int64), x.astype(np.int64)]
    if not np.array_equal(mapped, sampled):
        raise ValueError('Native assignment disagrees with exported mask at transcript coordinates')
    return mapped


def export_and_measure(root, data, segmented, source_fov):
    output = root / 'outputs'
    output.mkdir()
    raw = pd.read_csv(segmented / 'segmentation.csv', index_col=0)
    required = {'target', 'cell_id', 'x', 'y', 'z'}
    if not required <= set(raw):
        raise ValueError('Native transcript table lacks expected fields: ' + str(required - set(raw)))
    codebook = json.loads((data / 'codebook.json').read_text())['mappings']
    targets = [row['target'] for row in codebook]
    blanks = [name for name in targets if name.lower().startswith('blank')]
    genes = [name for name in targets if name not in blanks]
    if not set(raw['target']).issubset(targets):
        raise ValueError('Decoded targets are not in the acquired codebook')
    table = raw.copy()
    table['native_cell_id'] = table['cell_id']
    table['source_fov'] = source_fov
    table['native_fov_alias'] = 'fov_00000'
    table['is_blank'] = table['target'].isin(blanks)
    table['coordinate_units'] = 'pixels'
    # Native physical-coordinate fields derive from compatibility metadata, not calibration.
    table = table.drop(columns=[col for col in ('xc', 'yc', 'zc') if col in table])
    mask = tifffile.imread(segmented / 'mask.tiff')
    if mask.ndim != 2 or not np.issubdtype(mask.dtype, np.integer) or mask.min() < 0:
        raise ValueError('Expected a nonnegative integer 2D mask')
    cell_ids = np.unique(mask)
    cell_ids = cell_ids[cell_ids > 0]
    x, y = table['x'].to_numpy(), table['y'].to_numpy()
    if not (np.isfinite(x).all() and np.isfinite(y).all() and (x >= 0).all() and (y >= 0).all()
            and (x < mask.shape[1]).all() and (y < mask.shape[0]).all()):
        raise ValueError('Transcript coordinates fall outside the image')
    if not (table['z'] == 0).all():
        raise ValueError('Unexpected z coordinate in the 2D fixture')
    table['cell_id'] = map_native_assignments(table['native_cell_id'], mask, x, y)
    counts, assigned_gene = count_assigned(table, cell_ids, genes)
    obs = pd.DataFrame({'source_fov': source_fov, 'mask_label': cell_ids},
                       index=[f'fov{source_fov}_cell{int(label)}' for label in cell_ids])
    adata = anndata.AnnData(X=counts, obs=obs, var=pd.DataFrame(index=genes))
    adata.uns['coordinate_frame'] = 'FOV-local pixel coordinates; physical calibration unknown'
    adata.uns['count_semantics'] = 'Integer assigned gene transcripts; blank calls excluded from X and retained in transcripts.csv'
    adata.write_h5ad(output / 'counts.h5ad')
    reread = anndata.read_h5ad(output / 'counts.h5ad')
    if reread.X.dtype != np.int64 or int(reread.X.sum()) != int(assigned_gene.sum()):
        raise ValueError('H5AD reread violates integer count conservation')
    table.to_csv(output / 'transcripts.csv', index=False)
    tifffile.imwrite(output / 'cells.tif', mask)
    blank_count = int(table['is_blank'].sum())
    gene_count = len(table) - blank_count
    qc = {'source_fov': source_fov, 'transcripts': len(table), 'gene_transcripts': gene_count,
          'blank_transcripts': blank_count, 'blank_codewords': len(blanks), 'gene_codewords': len(genes),
          'normalized_blank_ratio': (blank_count / len(blanks)) / (gene_count / len(genes)) if gene_count and blanks else None,
          'cells': len(cell_ids), 'assigned_gene_transcripts': int(assigned_gene.sum()),
          'gene_assignment_fraction': float(assigned_gene.sum() / gene_count) if gene_count else None,
          'segmented_pixel_fraction': float(np.count_nonzero(mask) / mask.size),
          'count_sum': int(counts.sum()), 'count_conservation': True,
          'assignment_matches_mask': True,
          'out_of_bounds_transcripts': 0, 'count_dtype': str(counts.dtype),
          'blank_ratio_interpretation': 'Normalized control count ratio, not calibrated FDR',
          'registration_status': 'not_estimated_without_independent_round_references'}
    (output / 'qc.json').write_text(json.dumps(qc, indent=2, sort_keys=True) + '\n')
    nuclei = tifffile.imread(data / 'raw_images' / f'nuclei-fov_{source_fov:03d}-Z0-H0-C0.tiff')
    if nuclei.shape != mask.shape:
        raise ValueError('Native nuclei and mask shapes differ')
    lower, upper = np.percentile(nuclei, [1, 99.8])
    limits = [(0, mask.shape[1], 0, mask.shape[0]), (768, 1280, 768, 1280)]
    fig, axes = plt.subplots(1, 2, figsize=(12, 6), constrained_layout=True)
    boundaries = find_boundaries(mask)
    for ax, (x0, x1, y0, y1) in zip(axes, limits):
        ax.imshow(nuclei, cmap='gray', vmin=lower, vmax=upper)
        ax.imshow(np.ma.masked_where(~boundaries, boundaries), cmap='autumn', alpha=0.6, vmin=0, vmax=1)
        local = table[(table.x >= x0) & (table.x < x1) & (table.y >= y0) & (table.y < y1)]
        for is_blank, color, label in [(False, '#44e0df', 'Gene'), (True, '#f350be', 'Blank')]:
            points = local[local.is_blank == is_blank]
            ax.scatter(points.x, points.y, s=2, c=color, alpha=0.5, label=label)
        ax.set(xlim=(x0, x1), ylim=(y1, y0), xlabel='x (pixels)', ylabel='y (pixels)')
    axes[0].set_title(f'Source FOV {source_fov}: raw nuclei, masks and decoded calls')
    axes[1].set_title('Central crop; no reference cell annotation')
    axes[1].legend(markerscale=3)
    fig.savefig(output / 'overlay.png', dpi=140)
    plt.close(fig)
    return qc
