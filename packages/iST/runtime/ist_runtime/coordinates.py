"""Zero-based ZYX voxel coordinates shared by assignment and method adapters."""
import numpy as np


def voxel_indices(coordinates, shape):
    """Nearest voxel, half-up; reject invalid coordinates before rounding."""
    points = np.asarray(coordinates, dtype=float)
    if len(shape) != 3 or any(type(n) is not int or n <= 0 for n in shape):
        raise ValueError('Expected a positive ZYX shape')
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError('Expected finite N-by-3 z,y,x coordinates')
    if (points < 0).any() or (points > np.asarray(shape) - 1).any():
        raise ValueError('Transcript coordinate outside the acquired ROI')
    return np.floor(points + 0.5).astype(np.int64)


def assign_zyx(mask, coordinates):
    voxels = voxel_indices(coordinates, mask.shape)
    return mask[tuple(voxels.T)].astype(np.int64)
