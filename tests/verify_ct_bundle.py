"""Fresh-process check of the optional public CT review bundle."""

import json
from pathlib import Path
import sys
import traceback

import numpy as np
import slicer
import vtk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from slicer_computer_probe import settle


def verify():
    import ScreenCapture

    cache = ROOT / ".cache"
    record = json.loads((cache / "flash-dual-ich.json").read_text())["check"]["masks"]
    assert slicer.util.loadScene(str(cache / "SlicerAgent-ICH-ADAPT2.mrb"))
    settle()
    scene = slicer.mrmlScene
    hierarchy = scene.GetSubjectHierarchyNode()
    volume = scene.GetFirstNodeByClass("vtkMRMLScalarVolumeNode")
    nodes = slicer.util.getNodesByClass("vtkMRMLSegmentationNode")
    assert volume and len(nodes) == 2
    editable = []
    for node in nodes:
        item = hierarchy.GetItemByDataNode(node)
        assert item
        children = vtk.vtkIdList()
        hierarchy.GetItemChildren(item, children)
        assert children.GetNumberOfIds() == 1, node.GetName()
        seg = node.GetSegmentation().GetNthSegmentID(0)
        mesh = vtk.vtkPolyData()
        node.GetClosedSurfaceRepresentation(seg, mesh)
        assert node.GetDisplayNode().GetVisibility3D() and mesh.GetNumberOfCells() > 0
        key = "skull" if "Skull" in node.GetName() else "hematoma_candidate"
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(node, seg, volume)
        assert int(mask.sum()) == record[key]["voxels"]
        editable.append((node, seg, mask.copy()))
        print("Verified", key, int(mask.sum()), "voxels and", mesh.GetNumberOfCells(), "cells", flush=True)
    ScreenCapture.ScreenCaptureLogic().captureImageFromView(None, str(cache / "scene-reopened.png"))
    # The isolated process may edit this in-memory copy. Never save the edit.
    for node, seg, test_mask in editable:
        test_mask[0, 0, 0] = 1 - test_mask[0, 0, 0]
        slicer.util.updateSegmentBinaryLabelmapFromArray(test_mask, node, seg, volume)
        np.testing.assert_array_equal(slicer.util.arrayFromSegmentBinaryLabelmap(node, seg, volume), test_mask)
    print("PASS fresh hierarchy, surfaces and both editable labelmaps", flush=True)


if __name__ == "__main__":
    assert slicer.app.testingEnabled()
    try:
        verify()
        slicer.util.exit(0)
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
