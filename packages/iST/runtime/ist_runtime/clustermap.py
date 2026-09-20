"""Thin adapter to wanglab-broad/ClusterMap; native numerical code is unchanged.

API/axis references: starfinder d6a1e2e/example/sequential_workflow/run_clustermap.py
and the cellseg-benchmark c444c82 runner. Dataset-specific rotations, custom
thresholding, tiling and hull generation from those examples are not used here.
"""
import random
import numpy as np
import pandas as pd
from coordinates import voxel_indices


def native_inputs(table, image, genes):
    """Native stain lookup uses XYZ one-based integers and a YXZ image."""
    voxels = voxel_indices(table[['z', 'y', 'x']], image.shape)
    gene_ids = {gene: index + 1 for index, gene in enumerate(genes)}
    keep = table.target.isin(gene_ids).to_numpy()
    xyz = voxels[keep][:, [2, 1, 0]] + 1
    spots = pd.DataFrame(xyz, columns=['spot_location_1', 'spot_location_2', 'spot_location_3'])
    spots['gene'] = table.loc[keep, 'target'].map(gene_ids).to_numpy(dtype=np.int64)
    spots['transcript_id'] = np.flatnonzero(keep)
    return spots, image.transpose(1, 2, 0)


def segment(table, image, genes, parameters):
    from ClusterMap.clustermap import ClusterMap
    random.seed(0)
    np.random.seed(0)
    spots, stain = native_inputs(table, image, genes)
    if len(spots) < 3:
        raise ValueError('Too few gene transcripts for native ClusterMap')
    model = ClusterMap(spots=spots.copy(), gene_list=np.arange(1, len(genes) + 1), dapi=stain,
                       num_dims=3, xy_radius=parameters['xy_radius'], z_radius=parameters['z_radius'],
                       fast_preprocess=True, gauss_blur=True, sigma=3)
    if not model.dapi_binary.any():
        raise ValueError('Native staining preprocessing produced no foreground')
    model.preprocess(dapi_grid_interval=parameters['dapi_grid_interval'], pct_filter=parameters['pct_filter'])
    if not (model.spots.is_noise == 0).any():
        raise ValueError('Native preprocessing rejected all transcripts')
    model.min_spot_per_cell = parameters['min_spot_per_cell']
    model.segmentation(cell_num_threshold=parameters['cell_num_threshold'],
                       dapi_grid_interval=parameters['dapi_grid_interval'], add_dapi=True, use_genedis=True)
    result = model.spots
    identity = ['transcript_id', 'gene', 'spot_location_1', 'spot_location_2', 'spot_location_3']
    if not result[identity].equals(spots[identity]):
        raise ValueError('Native segmentation changed transcript identities or coordinates')
    labels = result.clustermap.to_numpy(dtype=float)
    if not np.isfinite(labels).all() or (labels < -1).any() or not np.equal(labels, np.floor(labels)).all():
        raise ValueError('Invalid native ClusterMap labels')
    return result
