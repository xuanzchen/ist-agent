"""Render reproducible MERFISH diagnostic panels from unchanged native inputs."""
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time
import traceback

from worker import digest, save, update_state


def measure(table, mask, qc):
    import numpy as np
    if mask.ndim != 2 or not np.issubdtype(mask.dtype, np.integer) or mask.min() < 0:
        raise ValueError('Expected nonnegative 2D mask labels')
    if not table.is_blank.isin([True, False]).all() or not (table.z == 0).all():
        raise ValueError('Expected explicit blank labels and a single z plane')
    xy = table[['x', 'y']].to_numpy()
    if not np.isfinite(xy).all() or (xy < 0).any() or (xy[:, 0] >= mask.shape[1]).any() or (xy[:, 1] >= mask.shape[0]).any():
        raise ValueError('Transcript coordinates fall outside the diagnostic image')
    gene = table[~table.is_blank]
    if len(gene) != qc['gene_transcripts'] or int(table.is_blank.sum()) != qc['blank_transcripts'] or int((gene.cell_id > 0).sum()) != qc['assigned_gene_transcripts']:
        raise ValueError('Diagnostic counts differ from parent QC')
    values = {f'global.{key}': qc[key] for key in ('gene_transcripts', 'blank_transcripts',
              'normalized_blank_ratio', 'gene_assignment_fraction', 'cells')}
    return values


def render(root, intent):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    import numpy as np
    import pandas as pd
    import tifffile
    from skimage.segmentation import find_boundaries

    paths = {key: Path(row['path']) for key, row in intent['inputs'].items()}
    fov = intent['source_fov']
    table = pd.read_csv(paths['transcripts.csv'])
    if not (table.source_fov == fov).all():
        raise ValueError('Diagnostic FOV differs from transcripts')
    mask = tifffile.imread(paths['cells.tif'])
    nuclei = tifffile.imread(paths[f'nuclei-fov_{fov:03d}-Z0-H0-C0.tiff'])
    readouts = [tifffile.imread(paths[f'primary_images-fov_{fov:03d}-Z0-H0-C{c}.tiff']) for c in (0, 1)]
    if any(image.shape != mask.shape for image in [nuclei, *readouts]):
        raise ValueError('Diagnostic image shapes differ; no resizing or axis relabeling')
    metrics = measure(table, mask, intent['baseline_qc'])
    height, width = mask.shape
    side = min(512, height, width)
    # Fixed spatial coverage, independent of decoded calls and candidate outcomes.
    rois = list(dict.fromkeys([(0, 0, side, side), ((width-side)//2, (height-side)//2,
            (width+side)//2, (height+side)//2), (width-side, height-side, width, height)]))
    limits = [tuple(float(x) for x in np.percentile(im, [1, 99.8])) for im in [nuclei, *readouts]]
    boundaries = find_boundaries(mask)
    output = root / 'outputs'
    output.mkdir()
    panels = []

    def display(ax, image, bounds, value_range, title):
        x0, y0, x1, y1 = bounds
        ax.imshow(image[y0:y1, x0:x1], cmap='gray', vmin=value_range[0], vmax=value_range[1],
                  extent=(x0-.5, x1-.5, y1-.5, y0-.5), interpolation='nearest')
        ax.set(title=title, xlabel='x (pixels)', ylabel='y (pixels)')

    def marks(ax, bounds):
        x0, y0, x1, y1 = bounds
        ax.imshow(np.ma.masked_where(~boundaries[y0:y1, x0:x1], boundaries[y0:y1, x0:x1]),
                  cmap='autumn', vmin=0, vmax=1, alpha=.65, interpolation='nearest',
                  extent=(x0-.5, x1-.5, y1-.5, y0-.5))
        local = table[(table.x >= x0) & (table.x < x1) & (table.y >= y0) & (table.y < y1)]
        for blank, color, label in [(False, '#00cfe8', 'Gene'), (True, '#ff54b7', 'Blank')]:
            points = local[local.is_blank == blank]
            ax.scatter(points.x, points.y, s=5, c=color, alpha=.65, label=label)
        ax.set_xlim(x0-.5, x1-.5)
        ax.set_ylim(y1-.5, y0-.5)
        return local

    fig, axes = plt.subplots(1, 2, figsize=(12, 6), constrained_layout=True)
    whole = (0, 0, width, height)
    for ax in axes:
        display(ax, nuclei, whole, limits[0], f'FOV {fov}: raw nuclei')
    marks(axes[1], whole)
    axes[1].set_title('Estimated boundaries and decoded calls')
    for i, (x0, y0, x1, y1) in enumerate(rois):
        axes[0].add_patch(Rectangle((x0-.5, y0-.5), x1-x0, y1-y0, fill=False, edgecolor='yellow'))
        axes[0].text(x0, y0+30, f'ROI {i}', color='yellow')
    axes[1].legend(markerscale=2)
    fig.savefig(output / 'overview.png', dpi=120)
    plt.close(fig)
    panels.append({'file': 'overview.png', 'bounds_xyxy': list(whole), 'purpose': 'Spatial overview and fixed ROI locations'})
    for i, bounds in enumerate(rois):
        fig, axes = plt.subplots(2, 2, figsize=(10, 10), constrained_layout=True)
        display(axes[0, 0], nuclei, bounds, limits[0], 'Raw nuclei; no annotations')
        display(axes[0, 1], nuclei, bounds, limits[0], 'Estimated boundaries + all decoded calls')
        local = marks(axes[0, 1], bounds)
        axes[0, 1].legend(markerscale=2)
        for c in (0, 1):
            display(axes[1, c], readouts[c], bounds, limits[c+1], f'Raw round 0, channel {c}; not decoder magnitude')
        fig.suptitle(f'FOV {fov}, ROI {i}, XYXY {bounds}; z=0, y increases downward')
        name = f'roi-{i}.png'
        fig.savefig(output / name, dpi=120)
        plt.close(fig)
        panels.append({'file': name, 'bounds_xyxy': list(bounds), 'purpose': 'Raw image context and estimated assignments'})
        genes = local[~local.is_blank]
        metrics.update({f'roi{i}.gene_transcripts': len(genes), f'roi{i}.blank_transcripts': int(local.is_blank.sum()),
                        f'roi{i}.unassigned_gene_transcripts': int((genes.cell_id == 0).sum())})
    report = {'version': 1, 'parent_run_id': intent['parent_run_id'], 'source_fov': fov,
              'coordinate_frame': 'FOV-local pixels, XYXY half-open ROI bounds, z=0, y downward',
              'magnitude_threshold': intent['magnitude_threshold'], 'metrics': metrics, 'panels': panels,
              'display': {'percentiles': [1, 99.8], 'ranges_nuclei_h0c0_h0c1': limits,
                          'policy': 'Whole-frame ranges shared across ROIs; display only, input pixels unchanged'},
              'interpretation': {'normalized_blank_ratio': 'Control proxy, not calibrated FDR or a failure diagnosis',
                  'gene_assignment_fraction': 'Assignment coverage, not missed detection or segmentation accuracy',
                  'raw_readouts': 'Only round 0; not enough to establish barcode correctness or round registration'},
              'unavailable': ['Rejected-pixel/decoder magnitude distributions', 'Reference cell annotations',
                              'Independent registration landmarks', 'Calibrated scientific acceptance thresholds'],
              'decision': 'No automatic tuning trigger. Inspect evidence; retain baseline or request a specific check when inconclusive.',
              'visual_review': 'Not performed by this worker; rendering is not model perception'}
    save(output / 'diagnostics.json', report)
    return {'panels': len(panels), 'source_fov': fov, 'parent_counts_verified': True,
            'scientific_status': 'review_required', 'visual_review_performed': False}


def main(request_path):
    if not os.environ.get('SLURM_JOB_ID'):
        raise RuntimeError('Diagnostics require Slurm')
    path = Path(request_path).resolve()
    root = path.parent
    intent = json.loads(path.read_text())['intent']
    started = time.monotonic()
    receipt = {'version': 1, 'run_id': intent['run_id'], 'job_id': os.environ['SLURM_JOB_ID'],
               'request_sha256': digest(path), 'status': 'failed',
               'limitations': ['MERFISH 2D fixture only; fixed ROIs do not cover every local defect',
                               'Diagnostic proxies and estimated cell boundaries are not biological ground truth']}
    try:
        for name, expected in intent['worker_sources'].items():
            if digest(root / 'code' / name) != expected:
                raise ValueError('Diagnostic worker snapshot changed')
        for row in intent['inputs'].values():
            if digest(row['path']) != row['sha256']:
                raise ValueError('Diagnostic input changed')
        update_state(root, 'diagnostics')
        if intent.get('decoder'):
            environment = {name: sys.version if name == 'python' else importlib.metadata.version(name)
                           for name in intent['decoder']['environment']}
            if environment != intent['decoder']['environment']:
                raise ValueError('Decoder numerical environment differs from parent')
            receipt['decoder_environment'] = environment
        qc = render(root, intent)
        if intent.get('decoder'):
            from decoder_diagnostics import replay
            update_state(root, 'decoder_evidence')
            decoder = replay(root, intent)
            path = root / 'outputs/diagnostics.json'
            report = json.loads(path.read_text())
            report['decoder'] = decoder
            report['metrics'].update(decoder['metrics'])
            report['unavailable'].remove('Rejected-pixel/decoder magnitude distributions')
            report['panels'] += [{'file': name, 'purpose': purpose} for name, purpose in
                [('decoder-distributions.png', 'Native magnitude and codeword-distance distributions'),
                 ('decoder-rejections.png', 'Spatial pixel and component rejection accounting')]]
            path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
            qc.update(decoder_replay_equal=True, panels=len(report['panels']))
        for row in intent['inputs'].values():
            if digest(row['path']) != row['sha256']:
                raise ValueError('Diagnostic input changed during rendering')
        receipt.update(status='passed', qc=qc,
            environment={name: importlib.metadata.version(name) for name in ('numpy', 'pandas', 'matplotlib', 'tifffile', 'scikit-image')},
            outputs=[{'path': str(p.relative_to(root)), 'bytes': p.stat().st_size, 'sha256': digest(p)}
                     for p in sorted((root / 'outputs').iterdir())])
    except Exception as exc:
        receipt['error'] = f'{type(exc).__name__}: {exc}'
        (root / 'error.log').write_text(traceback.format_exc())
    receipt.update(elapsed_seconds=time.monotonic()-started, completed_at=datetime.now(timezone.utc).isoformat())
    save(root / 'receipt.json', receipt)
    update_state(root, receipt['status'])
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
