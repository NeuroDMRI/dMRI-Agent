"""Exercise the scene and worker import boundaries without starting Slicer."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from backend import tractcloud_worker
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib import scene_server


class NativeDwiProperties(unittest.TestCase):
    def setUp(self):
        self.node = Mock()
        self.node.GetClassName.return_value = "vtkMRMLDiffusionWeightedVolumeNode"
        self.node.IsA.side_effect = lambda cls: cls == self.node.GetClassName()
        self.node.GetID.return_value = "vtkMRMLDiffusionWeightedVolumeNode2"
        self.node.GetName.return_value = "DWI"
        self.node.GetTransformNodeID.return_value = None
        image = self.node.GetImageData.return_value
        image.GetDimensions.return_value = (128, 128, 94)
        image.GetNumberOfScalarComponents.return_value = 43
        self.node.GetSpacing.return_value = (1.5, 1.5, 1.5)
        self.node.GetOrigin.return_value = (96, 96, -70.5)
        self.node.GetDiffusionGradients.return_value.GetNumberOfTuples.return_value = 43
        self.node.GetBValues.return_value = None

    def properties(self):
        # Exercise the production dispatch. Calling _dwi_properties directly
        # would miss a regression to Slicer's fragile text-based parser.
        node = self.node

        class SlicerHandler:
            def __init__(self, **kwargs):
                pass

            def handleRequest(self, method, uri, body):
                return self.nodeProperties(node)

            def nodeProperties(self, node):
                return {"default_parser": True}

        token = "a" * 32
        web = SimpleNamespace(SlicerHTTPServer=lambda **kw: kw["requestHandlers"][0])
        with patch.dict(
            sys.modules,
            WebServer=web,
            WebServerLib=SimpleNamespace(SlicerRequestHandler=SlicerHandler),
        ):
            server = scene_server.SceneServerController._slicer_server_factory(
                2016, scene_server.RevocableSceneAuthorization(token)
            )
            return server.handleRequest(
                "GET", f"/slicer/{token}/mrml/properties".encode(), b""
            )

    def test_dwi_without_b_values_still_exposes_native_geometry(self):
        with patch.dict(
            sys.modules, {"numpy": Mock(), "vtk.util.numpy_support": Mock()}
        ):
            props = self.properties()
        self.assertEqual(props["ID"], self.node.GetID())
        self.assertEqual(props["Dimensions"], [128, 128, 94])
        self.assertEqual(props["Components"], 43)
        self.assertEqual(props["GradientCount"], 43)
        self.assertNotIn("DiffusionBValueRange", props)
        json.dumps(props, allow_nan=False)

    def test_other_volumes_keep_slicer_parser(self):
        self.node.GetClassName.return_value = "vtkMRMLScalarVolumeNode"
        self.assertEqual(self.properties(), {"default_parser": True})

    def test_b_values_use_real_vtk_arrays_when_available(self):
        try:
            import numpy as np
            from vtkmodules.util import numpy_support
        except ModuleNotFoundError as exc:
            if exc.name not in ("numpy", "vtkmodules"):
                raise
            self.skipTest("Run the numeric array check in the CPU worker environment")
        values = np.array([0, 99, 100, 1200] + [1000] * 39, dtype=float)
        with patch.dict(sys.modules, {"vtk.util.numpy_support": numpy_support}):
            self.node.GetBValues.return_value = numpy_support.numpy_to_vtk(values)
            props = self.properties()
            self.assertEqual(props["BaselineCountBelow100"], 2)
            self.assertEqual(props["DiffusionBValueRange"], [100.0, 1200.0])
            values[0] = np.nan
            self.node.GetBValues.return_value = numpy_support.numpy_to_vtk(values)
            props = self.properties()
            self.assertNotIn("DiffusionBValueRange", props)
            json.dumps(props, allow_nan=False)


class WorkerColdStart(unittest.TestCase):
    def test_modular_vtk_satisfies_pinned_inference_imports(self):
        class RejectFullVTK:
            def find_spec(self, fullname, path, target=None):
                if fullname == "vtk" or fullname.startswith("vtkmodules.vtkRendering"):
                    raise AssertionError(f"Unexpected full VTK import: {fullname}")

        class ReaderReady(Exception):
            pass

        def probe_reader():
            # The pinned inference package imports vtk and vtk.util.numpy_support.
            # Neither import may initialize the desktop rendering stack.
            import vtk
            from vtk.util.numpy_support import vtk_to_numpy

            self.assertIsNotNone(vtk)
            self.assertIs(vtk_to_numpy, arrays.vtk_to_numpy)
            raise ReaderReady

        arrays = SimpleNamespace(vtk_to_numpy=Mock())
        stubs = {
            "torch": Mock(),
            "numpy": Mock(),
            "tractcloud.tract_mapping": SimpleNamespace(TRACT_NAMES=["CST"]),
            "vtkmodules": SimpleNamespace(),
            "vtkmodules.vtkIOXML": SimpleNamespace(vtkXMLPolyDataReader=probe_reader),
            "vtkmodules.util.numpy_support": arrays,
            "vtk.util.numpy_support": arrays,
        }
        with (
            patch.dict(sys.modules, stubs),
            patch.object(sys, "meta_path", [RejectFullVTK(), *sys.meta_path]),
            patch.object(sys, "path", sys.path.copy()),
        ):
            sys.modules.pop("vtk", None)
            with self.assertRaises(ReaderReady):
                tractcloud_worker.run(Path("."), "CST", "left")
