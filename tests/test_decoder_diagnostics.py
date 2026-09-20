"""Native numerical equivalence, threshold boundaries and honest pixel accounting."""
from pathlib import Path
import sys
import unittest

import numpy as np
import xarray as xr
from starfish import Codebook, ImageStack
from starfish.core.spots.DetectPixels.pixel_spot_decoder import PixelSpotDecoder

RUNTIME = Path(__file__).resolve().parents[1] / 'packages/iST/runtime/ist_runtime'
sys.path.insert(0, str(RUNTIME))
from decoder_diagnostics import observe, rejection_flags, summarize


class DecoderTests(unittest.TestCase):
    def fixture(self):
        codebook = Codebook.from_code_array([
            {'target': 'Gene-A', 'codeword': [{'r': 0, 'c': 0, 'v': 1}]},
            {'target': 'Blank-1', 'codeword': [{'r': 0, 'c': 1, 'v': 1}]}], n_round=1, n_channel=2)
        data = np.zeros((1, 2, 1, 8, 9), dtype=np.float32)
        data[0, 0, 0, 1:3, 1:3] = 700  # retained gene component
        data[0, 1, 0, 4:6, 5:7] = 750  # retained blank component
        data[0, 0, 0, 6, 1] = 700      # area rejection
        data[0, 0, 0, 2, 6] = 600      # magnitude rejection
        data[0, :, 0, 6, 7] = 700      # distance rejection
        decoder = PixelSpotDecoder(codebook, .2, .01*65536, 2, 999, n_workers=1)
        return decoder, ImageStack.from_numpy(data)

    def test_observer_matches_unmodified_native_outputs_and_preserves_input(self):
        decoder, stack = self.fixture()
        pixels = stack.xarray.values.copy()
        plain, plain_regions = decoder.run(stack, n_processes=1)
        # Native ImageStack logs accumulate per invocation; use identical fresh
        # pixels so both runs also have equivalent native history metadata.
        observed_stack = ImageStack.from_numpy(pixels.copy())
        with observe((1, 8, 9)) as state:
            captured, regions = decoder.run(observed_stack, n_processes=1)
        xr.testing.assert_identical(plain, captured)
        np.testing.assert_array_equal(regions.label_image, plain_regions.label_image)
        np.testing.assert_array_equal(stack.xarray.values, pixels)
        np.testing.assert_array_equal(observed_stack.xarray.values, pixels)
        summary = summarize(state, .01)
        self.assertEqual(sum(summary['pixel_status_counts'].values()), 72)
        self.assertEqual(summary['pixel_status_counts']['component_area'], 1)
        self.assertEqual(summary['pixel_status_counts']['distance_only'], 1)
        self.assertEqual(summary['components'], {'total': 3, 'passed_area': 2, 'rejected_area': 1})
        self.assertEqual(summary['groups']['gene']['lower_band_pixels'], 1)
        self.assertEqual(state['flags'].reshape(1, 8, 9)[0, 2, 6], 1)
        self.assertEqual(state['flags'].reshape(1, 8, 9)[0, 6, 1], 4)
        self.assertTrue(any('not predicted molecular yield' in value for value in summary['semantics']))

    def test_inclusive_pixel_cutoffs_and_independent_rejection_causes(self):
        threshold = 655.36
        magnitude = np.array([threshold, np.nextafter(threshold, 0), threshold, 0])
        distance = np.array([.2, .2, np.nextafter(.2, 1), 1])
        np.testing.assert_array_equal(rejection_flags(magnitude, distance, threshold, .2), [0, 1, 2, 3])
        with self.assertRaisesRegex(ValueError, 'Nonfinite'):
            rejection_flags(np.array([np.nan]), np.array([.1]), threshold, .2)

    def test_observers_are_restored_after_failure(self):
        original = Codebook.decode_metric
        descriptor = Codebook.__dict__['_normalize_features']
        with self.assertRaisesRegex(RuntimeError, 'interrupt'):
            with observe((1, 8, 9)):
                raise RuntimeError('interrupt')
        self.assertIs(Codebook.decode_metric, original)
        self.assertIs(Codebook.__dict__['_normalize_features'], descriptor)


if __name__ == '__main__':
    unittest.main(verbosity=2)
