"""Small, serialized input contract for the first segmentation stage."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SegmentationInput:
    parent_run_id: str
    shape_zyx: list
    spacing_um_zyx: list
    coordinate_frame: str
    files: dict
    axes: str = 'ZYX'
    units: str = 'pixel'
    origin: int = 0

    def __post_init__(self):
        if self.axes != 'ZYX' or self.units != 'pixel' or type(self.origin) is not int or self.origin != 0:
            raise ValueError('Segmentation requires zero-based ZYX pixel coordinates')
        if len(self.shape_zyx) != 3 or any(type(n) is not int or n <= 0 for n in self.shape_zyx):
            raise ValueError('Invalid segmentation image shape')
        if len(self.spacing_um_zyx) != 3 or any(
            type(n) not in (int, float) or not math.isfinite(n) or n <= 0 for n in self.spacing_um_zyx
        ):
            raise ValueError('Invalid physical scale metadata')
        if not self.parent_run_id or not self.coordinate_frame:
            raise ValueError('Parent and coordinate frame are required')
        if set(self.files) != {'transcripts', 'stain', 'codebook', 'parent_request', 'parent_receipt'}:
            raise ValueError('Incomplete segmentation input artifacts')

    def validate_arrays(self, table, image, genes):
        # Numerical dependencies are only needed on the worker, not the host.
        import numpy as np
        import pandas as pd
        if list(image.shape) != self.shape_zyx or not np.isfinite(image).all():
            raise ValueError('Staining image differs from the input contract')
        if not {'z', 'y', 'x', 'target', 'cell_id'} <= set(table.columns):
            raise ValueError('Missing transcript coordinates, targets or baseline assignments')
        if not table.index.equals(pd.RangeIndex(len(table))):
            raise ValueError('Source transcript rows must retain their original order')
        if not genes or len(genes) != len(set(genes)) or not set(table.target) <= set(genes) | {'background'}:
            raise ValueError('Transcript targets do not match the acquired codebook')
        labels = table.cell_id.to_numpy(dtype=float)
        if not np.isfinite(labels).all() or (labels < 0).any() or not np.equal(labels, np.floor(labels)).all():
            raise ValueError('Baseline assignments must be nonnegative integer labels')
