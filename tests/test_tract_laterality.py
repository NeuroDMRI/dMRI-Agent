"""Synthetic, anatomy-independent checks for CST hemisphere attribution."""

import json
import unittest

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    np = None

if np is not None:
    from backend.tract_laterality import split_sides


@unittest.skipIf(np is None, "Run in the TractCloud worker with NumPy")
class TractLateralityTests(unittest.TestCase):
    def setUp(self):
        z, y, x = np.ogrid[-18:19, -25:26, -20:21]
        self.mask = (x / 17) ** 2 + (y / 22) ** 2 + (z / 16) ** 2 <= 1
        # Both left and right R coordinates are positive. A global R=0
        # assumption would put every fiber on the wrong side for the left.
        self.mat = np.diag([-2.0, -2.0, 2.0, 1.0])
        self.mat[:3, 3] = [100, 50, -36]
        self.left = np.array([[50.0, 0.0, -16.0], [50.0, 0.0, 16.0]])
        self.right = self.left + [20, 0, 0]

    def test_ras_subject_center_and_direction_invariance(self):
        out = split_sides(
            [self.left, self.right[::-1], self.left[::-1]], self.mask, self.mat
        )
        self.assertEqual(out["left"], [0, 2])
        self.assertEqual(out["right"], [1])
        self.assertEqual(out["uncertain"], [])
        self.assertAlmostEqual(out["midline"]["r_mm"], 60)
        self.assertAlmostEqual(out["midline"]["mirror_dice"], 1)
        json.dumps(out, allow_nan=False)

    def test_permutation_and_voxel_flip_do_not_change_sides(self):
        mat = self.mat.copy()
        mat[:3, 0] *= -1
        mat[0, 3] = 20
        # Swap voxel i and k while preserving their world coordinates.
        out = split_sides(
            [self.left, self.right],
            self.mask[:, :, ::-1].transpose(2, 1, 0),
            mat[:, [2, 1, 0, 3]],
        )
        self.assertEqual(out["left"], [0])
        self.assertEqual(out["right"], [1])

    def test_isolated_superior_tip_in_margin_is_not_a_confident_side(self):
        z, y, x = np.ogrid[-50:51, -34:35, -30:31]
        mask = (x / 28) ** 2 + (y / 32) ** 2 + (z / 48) ** 2 <= 1
        affine = np.eye(4)
        affine[:3, 3] = [-30, -34, -50]
        line = np.array([[-6.0, 0, -38], [-6.0, 0, 37], [0.0, 0, 38]])
        result = split_sides([line, line[::-1]], mask, affine)
        self.assertEqual(result["uncertain"], [0, 1])
        self.assertEqual(result["uncertain_reasons"], {"near_midline": 2})

    def test_crossing_and_near_midline_are_ambiguous(self):
        both = np.array([self.left[0], self.right[1]])
        near = self.left + [10, 0, 0]
        high_contact = np.array([self.left[0], [50, 0, 9], [60, 0, 16]])
        out = split_sides([both, near, high_contact], self.mask, self.mat)
        self.assertEqual(out["uncertain"], [0, 1, 2])
        self.assertEqual(
            out["uncertain_reasons"], {"crosses_plane": 1, "near_midline": 2}
        )

    def test_dense_inferior_points_do_not_outvote_longer_superior_run(self):
        lower = np.linspace([60, 0, -16], [60, 0, -13], 500)
        full = np.vstack((lower, [50, 0, -7], self.left[-1]))
        out = split_sides([full, full[::-1]], self.mask, self.mat)
        self.assertEqual(out["left"], [0, 1])

    def test_short_and_flat_fibers_are_not_side_evidence(self):
        flat = np.array([self.left[0], self.right[0]])
        out = split_sides([self.left[:1], flat, np.empty((0, 3))], self.mask, self.mat)
        self.assertEqual(out["uncertain"], [0, 1, 2])

    def test_rejects_shifted_reference_and_nonfinite_points(self):
        shifted = self.mat.copy()
        shifted[0, 3] += 100
        with self.assertRaisesRegex(ValueError, "overlap"):
            split_sides([self.left, self.right], self.mask, shifted)
        with self.assertRaisesRegex(ValueError, "finite"):
            split_sides([self.left * np.nan], self.mask, self.mat)

    def test_uncertain_lines_keep_original_indices(self):
        # One unusable fiber among four valid lines must not shift the output IDs.
        off_grid = self.right + [0, 90, 0]
        lines = [self.right, self.left, off_grid, self.left, self.right]
        out = split_sides(lines, self.mask, self.mat)
        self.assertEqual(out["left"], [1, 3])
        self.assertEqual(out["right"], [0, 4])
        self.assertEqual(out["uncertain"], [2])
        self.assertEqual(out["uncertain_reasons"], {"outside_reference": 1})

    def test_rejects_unilateral_reference_away_from_image_edge(self):
        mask = self.mask.copy()
        mask[:, :, :20] = False
        with self.assertRaises(ValueError):
            split_sides([self.left], mask, self.mat)

    def test_rejects_bad_reference_and_geometry(self):
        oblique = self.mat.copy()
        oblique[0, 2] = 0.4
        for mask, mat in [
            (None, self.mat),
            (self.mask * 2, self.mat),
            (np.zeros_like(self.mask), self.mat),
            (self.mask[:, :, 10:], self.mat),
            (self.mask, np.zeros((4, 4))),
            (self.mask, oblique),
            (self.mask, None),
        ]:
            with self.subTest(shape=np.shape(mask)), self.assertRaises(ValueError):
                split_sides([self.left], mask, mat)

    def test_detects_tilt_in_mask_with_aligned_header(self):
        z, y, x = np.ogrid[-18:19, -25:26, -27:28]
        for displacement in [0.3 * z, 0.3 * y]:
            tilted = ((x - displacement) / 17) ** 2 + (y / 22) ** 2 + (z / 16) ** 2 <= 1
            with self.assertRaisesRegex(ValueError, "tilted"):
                split_sides([], tilted, self.mat)
