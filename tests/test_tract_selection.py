"""Streamline/ROI geometry tests independent of Slicer, VTK and the backend."""

import unittest

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    np = None

if np is not None:
    from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.tract_selection import _matches


@unittest.skipIf(np is None, "Streamline geometry requires NumPy")
class TractSelectionTests(unittest.TestCase):
    def setUp(self):
        self.mask = np.zeros((4, 5, 8), dtype=bool)
        self.mask[1, 2, 4] = True  # IJK center (4, 2, 1)

    def check_matches(self, lines, expected, *, affine=None, endpoints=False):
        points = np.concatenate(lines).astype(np.float64)
        offsets = np.cumsum([0] + [len(line) for line in lines], dtype=np.int64)
        if affine is None:
            affine = np.eye(4)
        actual = _matches(points, offsets, self.mask, affine, endpoints=endpoints)
        self.assertEqual(actual.dtype, np.dtype(bool))
        self.assertEqual(actual.shape, np.shape(expected))
        np.testing.assert_array_equal(actual, expected)

    def test_sparse_segments_and_polyline_offsets(self):
        lines = [
            [(-3, 2, 1), (10, 2, 1)],
            [(10, 2, 1), (-3, 2, 1)],
            # Only the spurious segment between these two lines would hit.
            [(0, 2, 1), (2, 2, 1)],
            [(6, 2, 1), (7, 2, 1)],
            [(0, 0, 1), (1, 2, 1), (6, 2, 1), (6, 4, 1)],
            # The chord between endpoints hits, but the actual path misses.
            [(1, 2, 1), (4, 4, 1), (7, 2, 1)],
        ]
        self.check_matches(lines, [True, True, False, False, True, False])

    def test_endpoint_order_and_zero_length_contact(self):
        lines = [
            [(4, 2, 1), (6, 2, 1)],
            [(2, 2, 1), (3, 2, 1), (3.5, 2, 1)],
            [(3, 2, 1), (4, 2, 1), (4.5, 2, 1)],
            [(3.5, 2, 1), (4.25, 2, 1)],
        ]
        self.check_matches(lines, [True, False, True, True])
        self.check_matches(
            lines,
            [[True, False], [False, True], [False, False], [True, True]],
            endpoints=True,
        )

    def test_half_open_faces_and_volume_bounds(self):
        self.mask.fill(False)
        self.mask[0, 0, 0] = self.mask[0, 0, -1] = True
        lines = [[(x, -1, 0), (x, 1, 0)] for x in (-1, -0.5, 0.5, 6.5, 7.5, 8)]
        self.check_matches(lines, [False, True, False, True, False, False])
        self.check_matches(
            [[(-1, 0, 0), (-0.5, 0, 0)], [(6.5, 0, 0), (7.5, 0, 0)]],
            [[False, True], [True, False]],
            endpoints=True,
        )

    def test_corner_contact_vs_short_crossing_in_both_directions(self):
        lines = [
            [(3, 2, 1), (4, 1, 1)],  # Tangent at (3.5, 1.5, 1).
            [(3, 2.0001, 1), (4, 1.0001, 1)],
            [(3, 1.9999, 1), (4, 0.9999, 1)],
            [(3, 1, 0), (5, 3, 2)],  # Enter and exit at opposite vertices.
        ]
        for direction in (1, -1):
            with self.subTest(direction=direction):
                self.check_matches(
                    [line[::direction] for line in lines], [False, True, False, True]
                )

    def test_affine_rotates_scales_and_translates_before_lookup(self):
        affine = np.array([[0, -2, 0, 6], [0.5, 0, 0, 1], [0, 0, 2, -1], [0, 0, 0, 1]])
        lines = [
            [(2, 4, 1), (2, -2, 1)],
            [(2, 1, 1), (2, 0, 1)],
            [(2, 0, 1), (2, 1, 1)],
            [(2, 1, 2), (2, 0, 2)],
        ]
        self.check_matches(lines, [True, True, True, False], affine=affine)
        self.check_matches(
            lines,
            [[False, False], [True, False], [False, True], [False, False]],
            affine=affine,
            endpoints=True,
        )

    def test_shared_point_ids_and_batch_boundary(self):
        points = np.array([(0, 2, 1), (7, 2, 1), (4, 2, 1)])
        ids = np.repeat([0, 1, 2], [32768, 2, 1])
        offsets = np.array([0, 32768, 32771])
        first = _matches(points, offsets, self.mask, np.eye(4), connectivity=ids)
        np.testing.assert_array_equal(first, [False, True])
        ends = _matches(
            points, offsets, self.mask, np.eye(4), endpoints=True, connectivity=ids
        )
        np.testing.assert_array_equal(ends, [[False, False], [False, True]])

    def test_random_segments_against_analytic_box_intersection(self):
        rng = np.random.default_rng(2026)
        lines = rng.uniform([0, 0, -1], [8, 5, 4], size=(512, 2, 3))
        start = lines[:, 0]
        delta = lines[:, 1] - start
        # Intersect each of the three slab intervals with segment parameter [0, 1].
        center = np.array([4, 2, 1])
        t0 = (center - 0.5 - start) / delta
        t1 = (center + 0.5 - start) / delta
        enter = np.maximum(0, np.minimum(t0, t1).max(axis=1))
        leave = np.minimum(1, np.maximum(t0, t1).min(axis=1))
        expected = enter < leave
        self.assertTrue(expected.any() and not expected.all())
        self.check_matches(lines, expected)
        self.check_matches(lines[:, ::-1], expected)


if __name__ == "__main__":
    unittest.main()
