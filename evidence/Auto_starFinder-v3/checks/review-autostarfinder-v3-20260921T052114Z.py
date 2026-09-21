"""Bounded independent contract audit and synthetic source-level probes."""
from __future__ import annotations
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import NamedTuple

assert os.environ.get('SLURM_JOB_ID'), 'Run inside Slurm'
repo = Path(__file__).resolve().parents[2]
workspace = repo / '.local/workspaces/autostarfinder-v3-clean-20260920T074758Z'
root = workspace / 'Auto_starFinder'
task = workspace / '.ist/tasks/annotate-auto-starfinder-20260920-529c6052'
native = root / '01_upstream_pipeline'
mode = sys.argv[1]
report = {'checked_at': datetime.now(timezone.utc).isoformat(),
          'job_id': os.environ['SLURM_JOB_ID'], 'mode': mode}

def load_nodes(path, *, functions=(), classes=(), assignments=(), namespace=None):
    tree = ast.parse(path.read_text())
    selected = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in functions:
            selected.append(node)
        elif isinstance(node, ast.ClassDef) and node.name in classes:
            selected.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in assignments for t in node.targets):
            selected.append(node)
    module = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), *selected], type_ignores=[])
    ast.fix_missing_locations(module)
    scope = {'__name__': '__isolated_review_probe__', **(namespace or {})}
    exec(compile(module, str(path), 'exec'), scope)
    return scope

def execute_lines(path, first, last, namespace):
    import textwrap
    source = '\n'.join(path.read_text().splitlines()[first - 1:last])
    exec(compile(textwrap.dedent(source), str(path), 'exec'), namespace)

if mode == 'structure':
    import yaml
    sys.path.insert(0, str(repo / 'packages/iST/runtime'))
    sys.path.insert(0, str(repo / 'packages/iST/agents/processing/skills/process-dataset/scripts'))
    import annotation_v3 as engine
    from ist_runtime import pipeline
    state = engine.state_at(task)
    engine.integrity(root, task, state)
    view = pipeline.inspect(root / 'pipeline.yaml')
    assert view['contract_sha256'] == state['published_sha256']
    source = yaml.safe_load((root / 'pipeline.yaml').read_text())
    workflows = []
    for workflow in source['workflows']:
        edges = []
        external = []
        for step in workflow['steps']:
            for port, binding in step.get('inputs', {}).items():
                if isinstance(binding, dict) and 'step' in binding:
                    edges.append({'from': binding['step'], 'to': step['id'], 'port': port})
                elif isinstance(binding, dict) and 'input' in binding:
                    external.append({'step': step['id'], 'port': port, 'input': binding['input']})
        workflows.append({'id': workflow['id'], 'steps': [s['uses'] for s in workflow['steps']],
                          'internal_input_edges': edges, 'external_bindings': external})
    reviews = {}
    for owner in [*view['modules'], 'overview']:
        review = engine.cached_review(root, task, state, owner)
        assert review is not None
        reviews[owner] = dict(Counter(f['severity'] for f in review['findings']))
    report.update(structural_validation_passed=True, publication_unchanged=True,
                  native_files_unchanged=len(json.loads((task / 'index.json').read_text())['files']),
                  contract_sha256=state['published_sha256'], workflows=workflows, reviews=reviews,
                  step_count=len(view['contract']['steps']), execution_task_count=len(view['execution_contract']['tasks']))
else:
    import numpy as np
    import pandas as pd
    results = {}
    report['versions'] = {'python': sys.version.split()[0], 'numpy': np.__version__, 'pandas': pd.__version__}
    array = np.array([-32768, -1, 0, 32767], dtype=np.int16)
    outputs = {}
    for name in ['p21_prepare_noRef_layout.py', 'p23_prepare_moveImages_tileconfig.py', 'p24_ashlar_stitch_mosaic.py']:
        scope = load_nodes(native / '02_FovIntegration' / name, functions=['convert_dtype'], namespace={'np': np})
        outputs[name] = scope['convert_dtype'](array, 'uint8').tolist()
        assert outputs[name] == [0, 0, 0, 255]
    results['signed_integer_conversion'] = {'input_int16': array.tolist(), 'native_uint8': outputs,
        'full_class_range_interpretation_uint8': [0, 127, 127, 255]}

    scope = load_nodes(native / '02_FovIntegration/generate_tile_position.py', functions=['generate_fov_grid'])
    grid = scope['generate_fov_grid'](2, 3, 1, 'S', 'R', 'U')
    locations = {value: [i, j] for i, row in enumerate(grid) for j, value in enumerate(row)}
    assert locations[2][1] < locations[1][1]
    results['snake_direction'] = {'rows': 2, 'cols': 3, 'primary': 'R', 'secondary': 'U', 'grid': grid,
        'first_move_column_delta': locations[2][1] - locations[1][1]}

    path = native / '04_CellReadsIntegration/segResultsStitch_v2_simple.py'
    frame = pd.DataFrame({'column': [np.nan], 'row': [7.0], 'cell_barcode': [np.nan], 'raw_cell_barcode': [np.nan]})
    scope = {'final_reads': frame}
    execute_lines(path, 131, 133, scope)
    assert frame['column'].iloc[0] == 0 and frame['cell_barcode'].iloc[0] == 0
    results['simple_merge_missing_values'] = {'input': 'NaN column/cell_barcode/raw_cell_barcode; row=7',
        'output': frame.to_dict(orient='records')}

    scope = {'cell_center_t': pd.DataFrame({'cell_barcode': [1]}),
             'remain_reads_t': pd.DataFrame({'cell_barcode': [1, 0], 'raw_cell_barcode': [0, -1],
                  'is_noise': [1, 1], 'spot_location_1': [5, 5], 'spot_location_2': [5, 5]}),
             'start_x_global': 0, 'end_x_global': 10, 'start_y_global': 0, 'end_y_global': 10}
    execute_lines(native / '04_CellReadsIntegration/segResultsStitch_v1_20260112.py', 442, 455, scope)
    assert len(scope['reads_within_cells']) == 0 and len(scope['reads_process_filtered']) == 1
    results['noise_predicates'] = {'is_noise': 1, 'assigned_retained': 0, 'process_retained': 1}

    with tempfile.TemporaryDirectory(prefix='ist-review-probes-', dir=repo / '.local/checks') as temporary:
        temp = Path(temporary)
        pos = temp / 'registration/Position001'
        pos.mkdir(parents=True)
        pd.DataFrame({'Gene': ['Actb_rbRNA', ' ', None, 'Gapdh_ntRNA'],
                      'x': [1, 2, 3, 4]}).to_csv(pos / 'points.csv', index=False)
        path = native / '01_spotDecoding/p05_extract_gene_counts.py'
        scope = load_nodes(path, functions=['parse_optional_int', 'position_number', 'iter_position_dirs',
                    'normalize_gene_label', 'output_prefix', 'extract_gene_counts'],
                    classes=['ExtractResult'], assignments=['POSITION_RE'],
                    namespace={'pd': pd, 'Counter': Counter, 're': re, 'Path': Path, 'NamedTuple': NamedTuple})
        result = scope['extract_gene_counts'](pos.parent, 'points.csv')
        summary = pd.read_csv(result.position_summary_csv).to_dict(orient='records')[0]
        suffixes = dict(pd.read_csv(result.suffix_summary_csv).itertuples(index=False, name=None))
        counts = int(pd.read_csv(result.gene_counts_csv)['gene_counts'].sum())
        assert summary['rows_total'] == 4 and summary['rows_used'] == 2 and suffixes['EMPTY'] == 2 and counts == 2
        results['gene_count_denominators'] = {'rows_total': 4, 'rows_used': 2, 'gene_count_sum': counts, 'suffix_counts': suffixes}

        if importlib.util.find_spec('tifffile'):
            import tifffile
            image = temp / 'identity.tif'
            tifffile.imwrite(image, np.array([[1, 2], [3, 4]], dtype=np.uint16))
            original = image.stat()
            before = hashlib.sha256(image.read_bytes()).hexdigest()
            identity = {'image': str(image.resolve()), 'height_px': 2, 'width_px': 2,
                        'dtype': 'uint16', 'size_bytes': original.st_size,
                        'mtime_epoch_s': original.st_mtime_ns // 1_000_000_000}
            with tifffile.TiffFile(image) as tif:
                offset = tif.pages[0].dataoffsets[0]
            with image.open('r+b') as stream:
                stream.seek(offset)
                stream.write(np.array([[5, 6], [7, 8]], dtype='<u2').tobytes())
            os.utime(image, ns=(original.st_atime_ns, original.st_mtime_ns))
            after = hashlib.sha256(image.read_bytes()).hexdigest()
            scope = load_nodes(native / '02_FovIntegration/p29_apply_mosaic_transform.py',
                              functions=['_validate_file_identity'], assignments=['IDENTITY_FIELDS'])
            scope['_validate_file_identity']('reference', identity, image, (2, 2))
            assert before != after
            results['metadata_identity_collision'] = {'native_validation_passed_after_pixel_change': True,
                                                      'before_sha256': before, 'after_sha256': after}

    if importlib.util.find_spec('shapely'):
        import shapely
        from shapely.geometry import box
        report['versions']['shapely'] = shapely.__version__
        cell = box(0, 0, 10, 10)
        touching_nucleus = box(0, 2, 2, 4)
        assert cell.contains(touching_nucleus) and cell.boundary.intersects(touching_nucleus.boundary)
        nucleus = box(3, 3, 4, 4)
        scope = {'nucleus_ordered': [], 'cell_polygons': {'geometry': [cell, box(2, 2, 12, 12)]},
                 'nuclei_polygons': {'geometry': {0: nucleus}}}
        execute_lines(native / '04_CellReadsIntegration/mask2zarr.py', 143, 147, scope)
        assert len(scope['nucleus_ordered']) == 2 and scope['nucleus_ordered'][0].equals(scope['nucleus_ordered'][1])
        results['nucleus_geometry'] = {'boundary_touching_nucleus_accepted': True,
                                      'input_nuclei': 1, 'input_cells': 2,
                                      'selected_nucleus_rows': 2, 'same_nucleus_selected_twice': True}
    else:
        results['nucleus_geometry'] = {'skipped': 'Shapely not installed in the selected existing environment'}
    report['probes'] = results

destination = repo / f'.local/checks/autostarfinder-v3-review-20260921T052114Z-{mode}.json'
with destination.open('x') as stream:
    stream.write(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
