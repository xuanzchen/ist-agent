"""Dataset-specific STARmap PLUS contract, grounded in Wang lab STARfinder.

This is a four-color, four-round route, not the STATES three-color topology.
Encoding: STARfinder EncodeBases.m, LoadCodebook.m and STARMapDataset.m at
d6a1e2e0d88a04676d26ad17bf5d20a4ff895161 (MIT).
"""
import csv
import hashlib
import json
from pathlib import Path

SOLID = {pair: color for color, pairs in enumerate(
    ('AA CC GG TT', 'AC CA GT TG', 'AG CT GA TC', 'AT CG GC TA'), 1)
    for pair in pairs.split()}


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def compile_genes(path):
    genes, codes = {}, set()
    for row in csv.reader(Path(path).read_text().splitlines()):
        if len(row) != 2:
            raise ValueError('Expected headerless gene,sequence CSV')
        gene, sequence = row
        if not gene or gene in genes or gene == 'background':
            raise ValueError('Invalid or duplicate gene name')
        if len(sequence) != 5 or set(sequence) - set('ACGT') or sequence[0] != 'C' or sequence[-1] != 'C':
            raise ValueError('Expected five bases with CC end anchors')
        reverse = sequence[::-1]
        code = ''.join(str(SOLID[reverse[i:i + 2]] - 1) for i in range(4))
        if code in codes:
            raise ValueError('Duplicate encoded barcode')
        genes[gene] = code
        codes.add(code)
    if not genes:
        raise ValueError('Empty codebook')
    return genes


def inspect_acquisition(site, fov=None):
    root = Path(site['dataset_root'])
    meta = json.loads((root / 'acquisition.json').read_text())
    if (meta['dataset'] != 'starfinder-starmap-plus-tissue' or meta['assay'] != 'STARmap PLUS'
            or meta['source_fov'] != 1 or fov not in (None, 1)
            or meta['rounds'] != [1, 2, 3, 4] or meta['sequencing_channels'] != [0, 1, 2, 3]
            or meta['sequence_orientation'] != 'reverse' or meta['encoding_table'] != SOLID
            or meta['channel_base_index'] != 1
            or meta['nuclei'] != {'round': 1, 'channel': 4, 'stain': 'PI'}
            or meta['crop'] != {'z': [0, 30], 'y': [1280, 1792], 'x': [1280, 1792]}):
        raise ValueError('Unsupported STARmap acquisition/chemistry; this route requires the collected tutorial ROI')
    genes = compile_genes(root / 'source/genes.csv')
    if len(genes) != 64:
        raise ValueError('Expected the author 64-gene codebook')
    expected = {f'images/round{r}/tile_1/image_ch{c}.tif' for r in range(1, 5) for c in range(4)}
    expected.add('images/round1/tile_1/image_ch4.tif')
    rows = meta['images']
    if len(rows) != 17 or {row['path'] for row in rows} != expected:
        raise ValueError('Missing/duplicate acquired round or channel')
    for row in [*rows, meta['gene_list']]:
        path = (root / row['path']).resolve()
        if not path.is_relative_to(root.resolve()) or sha256(path) != row['sha256']:
            raise ValueError('Acquired input identity mismatch')
    files = [root / 'acquisition.json', root / 'source/genes.csv', *[root / name for name in sorted(expected)]]
    return {'route': 'starmap-pystar', 'dataset': meta['dataset'], 'assay': meta['assay'], 'fovs': [1],
            'rounds': 4, 'readout_channels': 4, 'z_planes': 30, 'shape_zyx': [30, 512, 512],
            'targets': 64, 'blank_targets': 0, 'crop': meta['crop'], 'source_url': meta['record_url'],
            'files': [{'path': str(p.relative_to(root)), 'bytes': p.stat().st_size, 'sha256': sha256(p)} for p in files],
            'coordinate_frame': 'Native TIFF orientation; zero-based ROI-local z,y,x pixels in round 1',
            'registration': 'Native PyStar 3D global phase correlation plus Demons local refinement on four-channel amplicon aggregates',
            'processing_history': meta['processing_history'],
            'chemistry': 'Reverse five-base gene sequences; four adjacent two-base colors, zero-based channels 0..3, CC anchors',
            'limits': ['Single 512x512 ROI, not whole-tissue validation',
                       'All 64 pattern-valid codewords are genes; no blank-control FDR',
                       'TIFF physical metadata will be checked by the worker; no measured calibration claim'],
            'parameters': {'spot_threshold': {'default': 0.1, 'meaning': 'Max3D fraction of uint8 dtype ceiling'},
                           'quality_threshold': 'Native decoder fixed at 0.5; not an adjustable route parameter'}}


def build_config(data, output, spot_threshold, spacing_nm):
    return {
        'dataset': {'raw_data_path': str(data / 'images'),
                    'filename_pattern': 'round{round}/tile_{fov}/image_ch{ch}.tif',
                    'pixel_size_xy_nm': spacing_nm[1], 'pixel_size_z_nm': spacing_nm[0],
                    'dimensions': {'z': 30, 'height': 512, 'width': 512},
                    'io_chunk_size': {'z': 30, 'y': 256, 'x': 256}, 'fov_list': [1],
                    # PI is read separately for segmentation, never padded into sequencing.
                    'round_structure': {r: [0, 1, 2, 3] for r in range(1, 5)},
                    'channel_roles': {c: 'seq' for c in range(4)}},
        'codebook': {'gene_list': str(data / 'source/genes.csv'), 'channel_base_index': 1,
                     'encoding_tables': {'solid': SOLID},
                     'topology': {'func': 'reverse_string', 'physical_order': ['readout'],
                                  'structure': [{'id': 'readout', 'rounds': [1, 2, 3, 4],
                                                 'csv_slice': [1, 5], 'anchor_base': ['C', 'C'],
                                                 'encoding_table': 'solid'}]}},
        'pipeline': {
            # Entire input ROI; does not mean the entire 3072x3072 source FOV.
            'scope_mode': 'full_fov', 'accelerator': 'cpu',
            'field_semantics': {'representation': 'residual', 'composition': 'sequential_global_then_local',
                                'status': 'provisional'},
            'preprocessing': {'enable': True, 'native_volume_workers': 2, 'sequence': [
                {'method': 'min_max_normalize', 'params': {}},
                {'method': 'histogram_match', 'params': {'scope': 'inter_round'}},
                {'method': 'histogram_match', 'params': {'scope': 'intra_round'}}]},
            'registration': {'reference_round': 1,
                             'source': {'method': 'mip_all_channels', 'mip_channels': [0, 1, 2, 3]},
                             'global': {'enabled': True, 'method': 'phase_corr_3d', 'provider': 'native',
                                        'params': {'downsample_factor': 1, 'use_gpu': False, 'max_shift': 200}},
                             'local': {'enabled': True, 'method': 'demons_3d', 'provider': 'native',
                                       'params': {'demons_3d': {'num_iter': 50, 'smoothing_sigma': 1.0,
                                                                 'pyramid_levels': 1, 'use_tiling': False}}},
                             'save_displacement_fields': True},
            'spot_finding': {'algorithm': 'peak_local_max', 'provider': 'native', 'reference_round': 1,
                             'method': 'max_intensity', 'smooth_sigma': 1.0,
                             'peak_local_max': {'threshold_rel': spot_threshold}},
            'extraction': {'method': 'box_sum', 'provider': 'native', 'integration_box': [1, 3, 3],
                           'handle_out_of_bounds': 'pad_zero', 'transform_application_mode': 'image_warp'},
            'decoding': {'quality_threshold': 0.5, 'gating_mode': 'pattern_first', 'rules': [],
                         'weighted_rescue': {'enable': False}},
            'output': {'directory': str(output), 'save_qc_images': True}, 'qc': {'enable': True}}}
