"""Exercise the generated Python, capture envelope and public adapter without Slicer."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from backend.slicer_tools import mcp_slicer_load_tractography


class FiberNode:
    def __init__(self, scene, name=""):
        self.scene = scene
        self.name = name
        self.attributes = {}
        self.display = None
        self.poly = None
        self.parent = None

    def GetClassName(self):
        return "vtkMRMLFiberBundleNode"

    def GetName(self):
        return self.name

    def SetName(self, name):
        self.name = name

    def GetID(self):
        return f"node-{self.scene.nodes.index(self)}" if self in self.scene.nodes else None

    def GetAttribute(self, key):
        return self.attributes.get(key)

    def SetAttribute(self, key, value):
        self.attributes[key] = value

    def GetParentTransformNode(self):
        return self.parent

    def GetDisplayNode(self):
        return self.display

    def GetLineDisplayNode(self):
        return self.display

    def CreateDefaultDisplayNodes(self):
        self.display = Mock() if self.scene.display_available else None

    def GetPolyData(self):
        return self.poly


class Scene:
    def __init__(self):
        self.nodes = []
        self.files = {}
        self.registered = True
        self.display_available = True

    def IsNodeClassRegistered(self, cls):
        return self.registered

    def CreateNodeByClass(self, cls):
        if cls == "vtkMRMLFiberBundleNode":
            return FiberNode(self)
        assert cls == "vtkMRMLFiberBundleStorageNode"
        reader = SimpleNamespace()

        def read(node):
            node.poly = self.files[reader.name]
            return node.poly is not None

        reader.SetFileName = lambda name: setattr(reader, "name", name)
        reader.ReadData = read
        return reader

    def AddNode(self, node):
        self.nodes.append(node)

    def RemoveNode(self, node):
        self.nodes.remove(node)

    def GenerateUniqueName(self, name):
        return name + "_1" if any(n.name == name for n in self.nodes) else name


class TractographyLoaderTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.slicer = SimpleNamespace(
            mrmlScene=self.scene,
            util=SimpleNamespace(getNodesByClass=lambda cls: self.scene.nodes),
        )
        self.stamp = SimpleNamespace(st_size=100, st_mtime_ns=300)
        self.path = str(Path("白质 'A' #1.vtp").resolve())
        self.poly = Mock()
        self.poly.GetNumberOfLines.return_value = 3
        self.poly.GetNumberOfPoints.return_value = 14
        self.poly.GetMTime.return_value = 100
        self.scene.files[self.path] = self.poly
        clean_env = patch.dict(os.environ, PATH_MAPS="")
        clean_env.start()
        self.addCleanup(clean_env.stop)
        mock_transport = patch("backend.slicer_tools._execute_python_via_mcp", side_effect=self.execute)
        self.transport = mock_transport.start()
        self.addCleanup(mock_transport.stop)

    def execute(self, code, timeout_sec):
        scope = {}
        with (
            patch.dict(sys.modules, slicer=self.slicer),
            patch("os.path.isfile", side_effect=self.scene.files.__contains__),
            patch("os.stat", return_value=self.stamp),
        ):
            exec(code, scope)
        return True, scope["__execResult"], "", {"request_url": "local"}

    def load(self, path=None, **kwargs):
        return json.loads(mcp_slicer_load_tractography(self.path if path is None else path, **kwargs))

    def test_default_no_color_and_repeat(self):
        first = self.load()
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["tool"], "mcp_slicer_load_tractography")
        result = first["result"]
        self.assertEqual((result["points"], result["lines"]), (14, 3))
        self.assertFalse(result["reusedExistingNode"])
        self.assertEqual(result["path"], self.path)
        self.scene.nodes[0].display.SetColor.assert_not_called()
        again = self.load(visible=False, color="orange")
        self.assertTrue(again["result"]["reusedExistingNode"])
        self.assertEqual(again["result"]["node"], result["node"])
        self.scene.nodes[0].display.SetVisibility.assert_called_with(False)
        self.scene.nodes[0].display.SetColor.assert_called_once_with(0.95, 0.55, 0.20)
        self.assertEqual(len(self.scene.nodes), 1)

    def test_preserve_manual_node_and_same_name_from_another_directory(self):
        manual = FiberNode(self.scene, "CST")
        self.scene.AddNode(manual)
        self.assertTrue(self.load(node_name="CST")["ok"])
        other = str(Path("another/CST.vtk").resolve())
        self.scene.files[other] = self.poly
        loaded = self.load(other, node_name="CST")
        self.assertFalse(loaded["result"]["reusedExistingNode"])
        self.assertEqual(len(self.scene.nodes), 3)
        self.assertIsNone(manual.poly)
        self.assertIsNone(manual.display)
        self.assertFalse(manual.attributes)

    def test_no_replacement_on_user_edit_transform_or_file_change(self):
        self.assertTrue(self.load()["ok"])
        self.poly.GetMTime.return_value += 1
        self.assertFalse(self.load()["result"]["reusedExistingNode"])
        self.scene.nodes[-1].parent = object()
        self.assertFalse(self.load()["result"]["reusedExistingNode"])
        self.stamp.st_size += 10
        self.assertFalse(self.load()["result"]["reusedExistingNode"])
        self.assertEqual(len(self.scene.nodes), 4)

    def test_failed_read_or_empty_bundle_is_not_a_successful_capture(self):
        self.assertFalse(self.load("missing.vtk")["ok"])
        self.poly.GetNumberOfLines.return_value = 0
        self.assertFalse(self.load()["ok"])
        self.scene.files[self.path] = None
        self.assertFalse(self.load()["ok"])
        self.assertEqual(self.scene.nodes, [])

    def test_missing_extension_and_display_failure_leave_no_empty_bundle(self):
        self.scene.registered = False
        self.assertIn("SlicerDMRI", self.load()["error"])
        self.scene.registered = True
        self.scene.display_available = False
        self.assertFalse(self.load()["ok"])
        self.assertEqual(self.scene.nodes, [])

    def test_bad_arguments_do_not_execute_scene_code(self):
        self.assertFalse(self.load("")["ok"])
        self.assertFalse(self.load("unsupported.tck")["ok"])
        self.assertFalse(self.load(color="unknown")["ok"])
        for width in (0, float("nan"), float("inf")):
            self.assertFalse(self.load(line_width=width)["ok"])
        self.transport.assert_not_called()

    def test_malformed_receipt_and_transport_errors_fail_closed(self):
        self.transport.side_effect = None
        for result in (None, {}, {"ok": True}, {"ok": True, "result": {"ok": True, "lines": 5}}):
            self.transport.return_value = True, result, "", {}
            self.assertFalse(self.load()["ok"])
        self.transport.return_value = False, None, "service unavailable", {}
        self.assertFalse(self.load()["ok"])
