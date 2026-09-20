"""Classical PI segmentation and independently checked STARmap count export."""
import json
import numpy as np
import pandas as pd
import tifffile
import anndata
from scipy import ndimage as ndi
from skimage import filters, morphology, segmentation
from qc import count_assigned
from coordinates import assign_zyx


def export(root, data, genes, spacing_nm, registration):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    native = root / 'native/Position1/output_pystar'
    output = root / 'outputs'
    output.mkdir()
    table = pd.read_csv(native / 'decoded/decoded_fov_1.csv', dtype={'barcode': str})
    pre = pd.read_csv(native / 'decoded/decoded_fov_1_pre_pattern_check.csv', dtype={'barcode': str})
    spots = pd.read_csv(native / 'spots/spots_fov_1.csv')
    intensities = np.load(native / 'extraction/intensity_matrix_fov_1.npy', allow_pickle=False)
    if intensities.shape != (len(spots), 4, 4):
        raise ValueError('Native signal tensor has wrong row/round/channel dimensions')
    if not set(table.gene) <= set(genes) | {'background'}:
        raise ValueError('Native output includes a gene outside the acquired codebook')
    if len(table) and (not table.pattern_valid.all() or not (table.quality < 0.5).all()):
        raise ValueError('Native output violates the configured pattern/quality gate')
    for row in table.itertuples():
        if row.gene != 'background' and genes[row.gene] != row.barcode:
            raise ValueError('Native decoded identity differs from independently encoded gene list')

    pi = tifffile.imread(data / 'images/round1/tile_1/image_ch4.tif')
    spacing_um = np.asarray(spacing_nm) / 1000
    smooth = ndi.gaussian_filter(pi.astype(np.float32), sigma=(1, 2, 2))
    foreground = ndi.binary_fill_holes(smooth > filters.threshold_otsu(smooth))
    # Fixed baseline heuristics; no claim of learned or biological boundaries.
    components, _ = ndi.label(foreground)
    sizes = np.bincount(components.ravel())
    foreground &= sizes[components] >= 1000
    distance = ndi.distance_transform_edt(foreground, sampling=spacing_um)
    seeds, _ = ndi.label(morphology.h_maxima(distance, 0.5))
    nuclei = segmentation.watershed(-distance, seeds, mask=foreground).astype(np.uint32)
    cells = segmentation.expand_labels(nuclei, distance=2.0, spacing=spacing_um).astype(np.uint32)
    cell_ids = np.unique(cells)
    cell_ids = cell_ids[cell_ids > 0]
    table = table.rename(columns={'gene': 'target'})
    table['cell_id'] = assign_zyx(cells, table[['z', 'y', 'x']])
    table['nucleus_id'] = assign_zyx(nuclei, table[['z', 'y', 'x']])
    table['source_fov'] = 1
    table['transcript_id'] = np.arange(len(table), dtype=np.int64)
    table['source_z'] = table.z
    table['source_y'] = table.y + 1280
    table['source_x'] = table.x + 1280
    counts, assigned = count_assigned(table, cell_ids, list(genes))
    independent = pd.crosstab(table.loc[assigned, 'cell_id'], table.loc[assigned, 'target']).reindex(
        index=cell_ids, columns=list(genes), fill_value=0).to_numpy(dtype=np.int64)
    if not np.array_equal(counts.toarray(), independent):
        raise ValueError('Independent cell-by-gene recount disagrees')
    obs = pd.DataFrame({'source_fov': 1, 'mask_label': cell_ids},
                       index=[f'fov1_cell{label}' for label in cell_ids])
    obs.to_csv(output / 'cells.csv', index_label='cell_key')
    adata = anndata.AnnData(X=counts, obs=obs, var=pd.DataFrame(index=list(genes)))
    adata.uns['assay'] = 'STARmap PLUS'
    adata.uns['coordinate_frame'] = 'Round-1 ROI-local zero-based z,y,x pixels; native TIFF orientation'
    adata.uns['source_crop_origin_zyx'] = [0, 1280, 1280]
    adata.uns['spacing_nm_zyx'] = spacing_nm
    adata.uns['scale_status'] = 'Source ImageJ TIFF metadata, not independently instrument-calibrated'
    adata.uns['segmentation'] = 'PI 3D watershed nuclei expanded 2 micrometers; estimated cell territories'
    adata.uns['count_semantics'] = 'Integer assigned gene transcripts; background excluded'
    adata.write_h5ad(output / 'counts.h5ad')
    reread = anndata.read_h5ad(output / 'counts.h5ad')
    if reread.X.dtype != np.int64 or not np.array_equal(reread.X.toarray(), independent):
        raise ValueError('H5AD reread differs from independent cell-by-gene recount')
    table.to_csv(output / 'transcripts.csv', index=False)
    tifffile.imwrite(output / 'nuclei.tif', nuclei, metadata={'axes': 'ZYX'})
    tifffile.imwrite(output / 'cells.tif', cells, metadata={'axes': 'ZYX'})
    gene_count = int(table.target.isin(genes).sum())
    qc = {'source_fov': 1, 'assay': 'STARmap PLUS', 'spots': len(spots),
          'quality_pass_reads': len(pre), 'pattern_rejected_reads': len(pre) - len(table),
          'pattern_pass_fraction_after_quality': len(table) / len(pre) if len(pre) else None,
          'gene_transcripts': gene_count, 'background_transcripts': len(table) - gene_count,
          'gene_codewords': len(genes), 'blank_codewords': 0,
          'cells': len(cell_ids), 'assigned_gene_transcripts': int(assigned.sum()),
          'gene_assignment_fraction': float(assigned.sum() / gene_count) if gene_count else None,
          'count_sum': int(counts.sum()), 'count_conservation': True, 'count_dtype': str(counts.dtype),
          'assignment_matches_mask': True, 'out_of_bounds_transcripts': 0,
          'segmented_voxel_fraction': float(np.count_nonzero(cells) / cells.size),
          'registration': registration, 'segmentation_method': adata.uns['segmentation'],
          'scientific_status': 'exploratory; visual and biological validation required'}
    (output / 'qc.json').write_text(json.dumps(qc, indent=2) + '\n')
    fig, axes = plt.subplots(1, 2, figsize=(12, 6), constrained_layout=True)
    for ax, z in zip(axes, (10, 20)):
        ax.imshow(pi[z], cmap='gray', vmin=0, vmax=np.percentile(pi[z], 99.8))
        boundary = segmentation.find_boundaries(cells[z])
        ax.imshow(np.ma.masked_where(~boundary, boundary), cmap='autumn', alpha=0.6, vmin=0, vmax=1)
        nearby = table[(table.z - z).abs() <= 1]
        ax.scatter(nearby.x, nearby.y, s=4, c='#44e0df', alpha=0.7)
        ax.set(title=f'PI slice z={z}; calls within 1 z pixel', xlabel='x (pixels)', ylabel='y (pixels)')
    fig.savefig(output / 'overlay.png', dpi=130)
    plt.close(fig)
    return qc
