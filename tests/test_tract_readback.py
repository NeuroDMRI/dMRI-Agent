"""Verify native tract readback in world coordinates with non-contiguous source IDs."""

import sys
import unittest
from unittest.mock import Mock, patch

from slicer_extension.DMRIAgentSlicer.DMRIAgentLib import tract_bridge

try:
    import numpy as np
    from vtkmodules.util import numpy_support
    from vtkmodules.vtkCommonDataModel import vtkPolyData, vtkCellArray
    from vtkmodules.vtkCommonCore import vtkPoints
except ModuleNotFoundError as exc:
    if exc.name not in ("numpy", "vtkmodules"):
        raise
    np = None


@unittest.skipIf(np is None, "Run with the CPU worker NumPy and VTK")
class GeometryReadbackTest(unittest.TestCase):
    def setUp(self):
        self.world = np.eye(4)
        self.world[0, 0] = -1
        self.world[0, 3] = 3
        self.plane = {"r_mm": 3.0, "margin_mm": 1.0}
        self.left = [(5, 2, 10), (4, 1, -2)]
        self.right = [(-8, 1, -2), (-7, 1, 0), (-5, 2, 10)]
        self.middle = [(0, 0, 1), (0, 0, 2)]
        self.source = self.make_node([self.left, self.middle, self.right])

    @staticmethod
    def make_node(lines):
        poly = vtkPolyData()
        points, cells = vtkPoints(), vtkCellArray()
        for line in lines:
            cells.InsertNextCell(len(line))
            for point in line:
                cells.InsertCellPoint(points.InsertNextPoint(*point))
        poly.SetPoints(points)
        poly.SetLines(cells)
        node = Mock()
        node.GetPolyData.return_value = poly
        return node

    def read(self, lines, indices=(0, 2), world=None):
        with (
            patch.dict(sys.modules, {"vtk.util.numpy_support": numpy_support}),
            patch.object(
                tract_bridge,
                "_world_matrix",
                return_value=self.world if world is None else world,
            ),
        ):
            return tract_bridge._geometry_readback(
                self.source,
                self.make_node(lines),
                np.array(indices),
                self.world,
                self.plane,
            )

    def test_world_transform_and_reversed_line_direction(self):
        result = self.read([self.left, self.right])
        self.assertTrue(result["matches_selected_source_lines"])
        self.assertEqual(result["bounds_ras_mm"], [[-2, 11], [1, 2], [-2, 10]])
        self.assertEqual(
            result["superior_endpoints"], {"left": 1, "right": 1, "near_plane": 0}
        )

    def test_offsets_across_batch_boundary(self):
        lines = [self.left, self.middle, self.right] * 413
        self.source = self.make_node(lines)
        result = self.read(lines, indices=range(len(lines)))
        self.assertEqual(
            result["superior_endpoints"], {"left": 413, "right": 413, "near_plane": 413}
        )
        self.assertEqual(result["bounds_ras_mm"], [[-2, 11], [0, 2], [-2, 10]])

    def test_unchanged_count_is_not_sufficient(self):
        for lines in (
            [self.middle, self.right],
            [self.right, self.left],
            [self.left[::-1], self.right],
        ):
            with self.assertRaises(ValueError):
                self.read(lines)
        with self.assertRaises(ValueError):
            self.read([self.left, self.right], world=np.eye(4))


@unittest.skipIf(np is None, "Run with CPU worker NumPy and VTK")
class InputQualityTest(unittest.TestCase):
    def test_invalid_or_missing_gradient_row_prevents_tracking(self):
        directions = np.array(
            [
                [0, 0, 0],
                [1, 0, 0],
                [0, 1, 0],
                [0, 0, 1],
                [1, 1, 0],
                [0, 1, 1],
                [1, 0, 1],
                [1, 1, 1],
            ],
            dtype=float,
        )
        node = Mock()
        node.GetTransformNodeID.return_value = None
        node.GetImageData.return_value.GetNumberOfScalarComponents.return_value = len(
            directions
        )
        node.GetBValues.return_value = numpy_support.numpy_to_vtk(
            np.array([0] + [1000] * 7, dtype=float)
        )
        node.GetDiffusionGradients.return_value = numpy_support.numpy_to_vtk(directions)
        with patch.dict(sys.modules, {"vtk.util.numpy_support": numpy_support}):
            tract_bridge._tensor_sample(node)
            directions[-1] = 0
            with self.assertRaisesRegex(ValueError, "Zero direction"):
                tract_bridge._tensor_sample(node)
            node.GetDiffusionGradients.return_value = None
            with self.assertRaisesRegex(ValueError, "Missing DWI"):
                tract_bridge._tensor_sample(node)
            node.GetTransformNodeID.return_value = "unresolved"
            with self.assertRaisesRegex(ValueError, "native"):
                tract_bridge._tensor_sample(node)

    def test_check_world_overlap_includes_axis_transform(self):
        mask = np.zeros((17, 19, 23), dtype=np.uint8)
        mask[5:12, 8:14, 3:8] = 1
        pos = np.array([[4, 9, 8], [6, 11, 9]], float)
        affine = np.diag([-2, 2, 2, 1.0])
        affine[:3, 3] = [80, -15, -8]
        tract_bridge._check_overlap(pos, affine, mask, affine)
        with self.assertRaisesRegex(ValueError, "overlap"):
            tract_bridge._check_overlap(pos, np.eye(4), mask, affine)
        with self.assertRaisesRegex(ValueError, "transform"):
            tract_bridge._check_overlap(pos, np.eye(4), mask, np.zeros((4, 4)))

    def test_in_place_edits_change_content_key(self):
        pts = np.array([[1, 2, 3], [4, 5, 6]], np.float32)
        raw = np.array([0, 1, 0], np.uint8)
        original = tract_bridge._digest(pts, raw)
        self.assertEqual(original, tract_bridge._digest(pts.copy(), raw.copy()))
        pts[0, 0] += 1
        self.assertNotEqual(original, tract_bridge._digest(pts, raw))
        pts[0, 0] -= 1
        raw[2] = 1
        self.assertNotEqual(original, tract_bridge._digest(pts, raw))
