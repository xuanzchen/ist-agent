"""Observe the pinned native decoder; preserve its outputs and reject unequal replay."""
from contextlib import contextmanager
import inspect
import json
from pathlib import Path
import random
import runpy
import sys

PIPEFISH_COMMIT = '2e31b8ddd4d509c7bbcb983ad41e401687623ddb'
STARFISH_COMMIT = '307fa29c81140010875596814542c5bd40a96517'
SOURCE_FILES = ('codebook/codebook.py', 'spots/DetectPixels/pixel_spot_decoder.py',
                'spots/DetectPixels/combine_adjacent_features.py',
                'intensity_table/intensity_table.py', 'image/Filter/clip_percentile_to_zero.py')
MAGNITUDE_METRICS = ('decoder.upper_band_gene_pixel_fraction', 'decoder.upper_band_blank_pixel_fraction',
                     'decoder.lower_band_gene_pixels', 'decoder.lower_band_blank_pixels')


def rejection_flags(magnitude, distance, minimum, maximum):
    import numpy as np
    if not np.isfinite(magnitude).all() or not np.isfinite(distance).all():
        raise ValueError('Nonfinite native decoder evidence')
    return (magnitude < minimum).astype(np.uint8) | ((distance > maximum).astype(np.uint8) << 1)


@contextmanager
def observe(shape):
    """Read-only observers around native normalization, decoding and component assembly."""
    import numpy as np
    import pandas as pd
    from starfish import Codebook
    from starfish.core.spots.DetectPixels.combine_adjacent_features import CombineAdjacentFeatures

    count = int(np.prod(shape))
    state = {'metric_calls': 0, 'component_calls': 0}
    normalize_descriptor = Codebook.__dict__['_normalize_features']
    original_normalize = Codebook._normalize_features
    original_metric = Codebook.decode_metric
    original_combine = CombineAdjacentFeatures.run

    def normalize(array, norm_order):
        result = original_normalize(array, norm_order)
        if array.sizes.get('features') == count:
            state['magnitude'] = result[1].copy()
        return result

    def metric(self, intensities, *args, **kwargs):
        result = original_metric(self, intensities, *args, **kwargs)
        if intensities.sizes.get('features') != count:
            return result  # Native rescaling iterations use a cropped image.
        state['metric_calls'] += 1
        if state['metric_calls'] != 1:
            raise ValueError('Expected one full-FOV decoder call')
        bound = inspect.signature(original_metric).bind(self, intensities, *args, **kwargs)
        bound.apply_defaults()
        state['thresholds'] = {key: bound.arguments[key] for key in ('min_intensity', 'max_distance', 'norm_order', 'pnorm')}
        flat = np.arange(count)
        for axis, values in [('z', flat // (shape[1]*shape[2])), ('y', (flat // shape[2]) % shape[1]), ('x', flat % shape[2])]:
            if not np.array_equal(result[axis].values, values):
                raise ValueError('Native pixel table is not the declared ZYX grid')
        state['targets'] = self['target'].values.astype(str)
        ids = pd.Categorical(result['target'].values, categories=state['targets']).codes
        if (ids < 0).any():
            raise ValueError('Native nearest target is absent from the codebook')
        state['nearest_code'] = ids.astype(np.int16)
        state['distance'] = result['distance'].values.copy()
        state['flags'] = rejection_flags(state['magnitude'], state['distance'],
            state['thresholds']['min_intensity'], state['thresholds']['max_distance'])
        if not np.array_equal(state['flags'] == 0, result['passes_thresholds'].values):
            raise ValueError('Observed pixel filter semantics differ from native decoder')
        return result

    def combine(self, intensities, *args, **kwargs):
        result = original_combine(self, intensities, *args, **kwargs)
        if intensities.sizes.get('features') != count:
            return result
        state['component_calls'] += 1
        spots, regions = result
        frame = pd.DataFrame({name: spots[name].values for name in ('features', 'target', 'z', 'y', 'x', 'distance', 'passes_thresholds')})
        frame['component_label'] = [p.label for p in regions.region_properties]
        frame['area_pixels'] = [p.area for p in regions.region_properties]
        passed = frame['passes_thresholds'].to_numpy(dtype=bool)
        if not np.array_equal(passed, (frame.area_pixels >= self._min_area) & (frame.area_pixels < self._max_area)):
            raise ValueError('Observed area filter differs from native component assembly')
        state['area_bounds'] = [self._min_area, self._max_area]
        state['components'] = frame
        labels = regions.label_image.reshape(-1).astype(np.int32)
        area_failed = np.zeros(int(labels.max())+1, dtype=bool)
        area_failed[frame.component_label.to_numpy(dtype=int)] = ~passed
        state['flags'] |= area_failed[labels].astype(np.uint8) << 2
        state['component_label'] = labels
        return result

    Codebook._normalize_features = staticmethod(normalize)
    Codebook.decode_metric = metric
    CombineAdjacentFeatures.run = combine
    try:
        yield state
    finally:
        Codebook._normalize_features = normalize_descriptor
        Codebook.decode_metric = original_metric
        CombineAdjacentFeatures.run = original_combine


def summarize(state, cli_threshold):
    import numpy as np
    magnitude = state['magnitude'] / 65536.0
    distance_ok = state['distance'] <= state['thresholds']['max_distance']
    blanks = np.array([t.lower().startswith('blank') for t in state['targets']])
    near_blank = blanks[state['nearest_code']]
    metrics = {}
    groups = {}
    for name, mask in [('gene', ~near_blank), ('blank', near_blank)]:
        valid = mask & distance_ok
        passed = valid & (magnitude >= cli_threshold)
        low = valid & (magnitude >= .8*cli_threshold) & (magnitude < cli_threshold)
        high = valid & (magnitude >= cli_threshold) & (magnitude < 1.2*cli_threshold)
        groups[name] = {'distance_passing_pixels': int(valid.sum()), 'magnitude_passing_pixels': int(passed.sum()),
                        'lower_band_pixels': int(low.sum()), 'upper_band_pixels': int(high.sum())}
        metrics[f'decoder.lower_band_{name}_pixels'] = int(low.sum())
        metrics[f'decoder.upper_band_{name}_pixel_fraction'] = float(high.sum()/passed.sum()) if passed.any() else None
    components = state['components']
    reasons = {name: int((state['flags'] == flag).sum()) for flag, name in
               [(0, 'contributes_to_retained_component'), (1, 'magnitude_only'),
                (2, 'distance_only'), (3, 'magnitude_and_distance'), (4, 'component_area')]}
    if sum(reasons.values()) != len(magnitude):
        raise ValueError('Pixel rejection accounting does not conserve pixels')
    return {'metrics': metrics, 'groups': groups, 'pixel_status_counts': reasons,
            'components': {'total': len(components), 'passed_area': int(components.passes_thresholds.sum()),
                           'rejected_area': int((~components.passes_thresholds.astype(bool)).sum())},
            'bands_cli_units': {'lower': [.8*cli_threshold, cli_threshold], 'upper': [cli_threshold, 1.2*cli_threshold]},
            'thresholds': {**state['thresholds'], 'cli_magnitude': cli_threshold, 'area_pixels': state['area_bounds']},
            'semantics': ['Nearest gene/blank is a codebook hypothesis, including for rejected pixels; not molecular truth',
                          'Magnitude is the native L2 norm before unit normalization; CLI fractions below 1 are multiplied by 65536',
                          'Magnitude >= cutoff and distance <= cutoff; component area >= minimum and < maximum',
                          'Bands describe fixed-baseline-scale pixels, not predicted molecular yield or candidate performance',
                          'Native scale estimation uses the threshold; every candidate must rerun native scaling and component assembly'],
            'spatial_arrays': 'decoder-pixels.npz: arrays in ZYX; nearest_code indexes targets; flags 1=magnitude, 2=distance, 4=area',
            'component_table': 'decoder-components.csv: all native components before area filtering'}


def plot(output, state, report, shape):
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.colors import ListedColormap

    threshold = report['thresholds']['cli_magnitude']
    magnitude = state['magnitude'] / 65536.0
    blank = np.array([t.lower().startswith('blank') for t in state['targets']])[state['nearest_code']]
    distance_ok = state['distance'] <= report['thresholds']['max_distance']
    edges = np.r_[0., np.geomspace(max(threshold/100, 1e-12), max(float(magnitude.max())*1.001, threshold*2), 100)]
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
    for group, color, label in [(~blank, '#007a8a', 'Nearest gene'), (blank, '#c23987', 'Nearest blank')]:
        selected = group & distance_ok
        axes[0].hist(magnitude[selected], bins=edges, histtype='step', density=False, color=color, label=label)
        axes[1].hist(state['distance'][group & (magnitude >= threshold)], bins=np.linspace(0, 1.5, 80),
                     histtype='step', color=color, label=label)
    axes[0].axvline(threshold, c='black', ls='--')
    axes[0].axvspan(.8*threshold, 1.2*threshold, color='gray', alpha=.15)
    axes[0].set_xscale('symlog', linthresh=threshold/100)
    axes[0].set(yscale='log', xlabel='Native magnitude / 65536 (CLI units)',
                ylabel='Pixel count', title='Distance-passing pixels; fixed baseline scale')
    axes[1].axvline(report['thresholds']['max_distance'], c='black', ls='--')
    axes[1].set(yscale='log', xlabel='Distance to nearest normalized codeword', ylabel='Pixel count',
                title='Magnitude-passing pixels; not transcript counts')
    for ax in axes:
        ax.legend()
    fig.savefig(output / 'decoder-distributions.png', dpi=120)
    plt.close(fig)
    flags = state['flags'].reshape(shape)[0]
    colors = ListedColormap(['#22a884', '#4673ad', '#e89032', '#51426e', '#db4c67'])
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
    image = axes[0].imshow(flags, cmap=colors, vmin=-.5, vmax=4.5, interpolation='nearest')
    axes[0].set(title='Native filtering status, z=0', xlabel='x (pixels)', ylabel='y (pixels)')
    bar = fig.colorbar(image, ax=axes[0], ticks=range(5))
    bar.ax.set_yticklabels(['retained component', 'magnitude', 'distance', 'both pixel filters', 'component area'])
    axes[1].barh(list(report['pixel_status_counts']), list(report['pixel_status_counts'].values()))
    axes[1].set(xlabel='Pixels', title='Exhaustive status accounting')
    fig.savefig(output / 'decoder-rejections.png', dpi=120)
    plt.close(fig)


def replay(root, intent):
    import numpy as np
    import pandas as pd
    import xarray as xr
    from worker import save

    recipe = intent['decoder']
    # Check installed numerical code actually matches the pinned observed source.
    import starfish.core
    if Path(starfish.core.__file__).resolve().parent != Path(recipe['installed_core']):
        raise ValueError('Loaded starfish differs from the verified decoder installation')
    shape = (1, 2048, 2048)
    old_argv, old_stdout = sys.argv, sys.stdout
    random.seed(0)
    np.random.seed(0)
    try:
        sys.argv = [recipe['driver'], *recipe['arguments']]
        with observe(shape) as state:
            runpy.run_path(recipe['driver'], run_name='__main__')
    finally:
        sys.argv, sys.stdout = old_argv, old_stdout
    if state['metric_calls'] != 1 or state['component_calls'] != 1:
        raise ValueError('Full-FOV native evidence was not captured exactly once')
    if state['thresholds']['min_intensity'] != intent['magnitude_threshold'] * 65536 or state['thresholds']['norm_order'] != 2:
        raise ValueError('Native threshold units or norm changed')
    output = root / 'outputs'
    current = root / 'tmp/pipeline/4_Decoded_pipeline/cdf/fov_00000_decoded.cdf'
    with xr.open_dataarray(recipe['parent_cdf']) as old, xr.open_dataarray(current) as new:
        xr.testing.assert_equal(old, new)
        accepted = pd.read_csv(intent['inputs']['transcripts.csv']['path']).sort_values('features')
        order = np.argsort(new['features'].values)
        for column in ('features', 'target', 'x', 'y', 'z', 'distance'):
            values = new[column].values[order]
            if column == 'target':
                np.testing.assert_array_equal(values.astype(str), accepted[column].to_numpy(dtype=str))
            else:
                np.testing.assert_allclose(values, accepted[column].to_numpy(), rtol=1e-12, atol=1e-12)
    # Only publish numerical evidence after equality against native and hashed exports.
    state['components'].to_csv(output / 'decoder-components.csv', index=False)
    np.savez_compressed(output / 'decoder-pixels.npz', targets=state['targets'],
        **{key: state[key].reshape(shape) for key in ('magnitude', 'distance', 'nearest_code', 'flags', 'component_label')})
    report = summarize(state, intent['magnitude_threshold'])
    report['equivalence_verified'] = True
    report['source'] = {'pipefish_commit': recipe['pipefish_commit'], 'starfish_commit': STARFISH_COMMIT,
                        'scaling': 'Original CLI --rescale, seed 0; includes original scale estimation'}
    plot(output, state, report, shape)
    save(output / 'decoder-report.json', report)
    return report
