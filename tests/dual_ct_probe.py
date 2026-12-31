"""Run with Slicer --testing, never in a working clinical scene."""

import os
from pathlib import Path
import sys
import traceback

import numpy as np
import slicer

sys.path.insert(0, str(Path(__file__).parent))
from slicer_computer_probe import setup, settle, ROOT, SlicerComputer, readback_ct


def run(sample):
    import ScreenCapture
    import vtk

    os.environ["SLICER_AGENT_SAMPLE"] = sample
    source, original = setup()
    comp = SlicerComputer()

    def apply(module, target=None):
        obs = comp._run({"action": "observe", "view": "Red"})
        result = comp._run(dict(action="module", module=module, target=target, frame=obs["frame"]))
        print(result, flush=True)
        settle()
        return result

    apply("Volumes")
    apply("SegmentEditor", "skull")
    outcome = apply("SegmentEditor", "hematoma_candidate")
    assert outcome["created"] == (sample == "ICH-ADAPT2")
    stats = apply("SegmentStatistics")
    assert stats["verified"]
    for item in comp.ct.nodes.values():
        mesh = vtk.vtkPolyData()
        item[0].GetClosedSurfaceRepresentation(item[1], mesh)
        assert mesh.GetNumberOfCells() > 0
    ScreenCapture.ScreenCaptureLogic().captureImageFromView(
        None, str(ROOT / ".cache" / (sample + "-dual.png"))
    )
    if sample == "ICH-ADAPT2" and os.environ.get("SLICER_AGENT_TEST_BUNDLE") == "1":
        verify_bundle(comp, source, original)
        return
    for _ in range(len(comp.ct.nodes)):
        print("undo", comp.undo(), flush=True)
        settle()
    assert not comp.ct.nodes
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), original)
    print("PASS", sample, flush=True)


def verify_bundle(comp, source, original):
    """Export only the isolated public fixture and verify a clean scene reload."""
    import json

    cache = ROOT / ".cache"
    bundle = cache / "SlicerAgent-ICH-ADAPT2.mrb"
    receipt = cache / "flash-dual-ich.json"
    check = readback_ct(comp, source, original)
    if receipt.exists():
        assert check == json.loads(receipt.read_text())["check"]
    expected = {
        n.GetName(): slicer.util.arrayFromSegmentBinaryLabelmap(n, s, source).copy()
        for n, s, _ in comp.ct.nodes.values()
    }
    assert len(expected) == 2
    assert slicer.util.saveScene(str(bundle))
    slicer.mrmlScene.Clear(0)
    assert slicer.util.loadScene(str(bundle))
    settle()
    volume = slicer.mrmlScene.GetFirstNodeByClass("vtkMRMLScalarVolumeNode")
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(volume), original)
    nodes = slicer.util.getNodesByClass("vtkMRMLSegmentationNode")
    assert len(nodes) == 2
    for node in nodes:
        assert node.GetDisplayNode().GetVisibility3D()
        seg = node.GetSegmentation().GetNthSegmentID(0)
        actual = slicer.util.arrayFromSegmentBinaryLabelmap(node, seg, volume)
        np.testing.assert_array_equal(actual, expected[node.GetName()])
    print("PASS bundle round trip, both masks and original CT", flush=True)


def phantom():
    from DMRIAgentLib.ct_reconstruction import find_focus

    z, y, x = np.ogrid[-10:11, -92:93, -96:97]
    radius = np.sqrt((x / 69) ** 2 + (y / 78) ** 2 + (z / 20) ** 2)
    skull = (radius >= 0.9) & (radius <= 1)
    lesion = ((x - 24) / 17) ** 2 + ((y + 9) / 13) ** 2 + (z / 5) ** 2 <= 1
    data = np.where(radius <= 1, 32, -1000).astype(np.int16)
    data[skull] = 1024
    data[lesion] = 72
    data[8:11, 68:72, 76:80] = 75  # isolated distractor
    spacing = (0.95, 0.95, 3.0)
    both = data.copy()
    both[lesion[:, :, ::-1]] = 72
    assert find_focus(both, spacing)[1] == "multiple_foci"
    source = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "Known CT phantom")
    source.SetSpacing(*spacing)
    source.SetOrigin(-96 * 0.95, -92 * 0.95, -30)
    slicer.util.updateVolumeFromArray(source, data.copy())
    source.CreateDefaultDisplayNodes()
    slicer.util.setSliceViewerLayers(background=source, fit=True)
    slicer.util.resetSliceViews()
    settle()
    comp = SlicerComputer()

    def action(module, target=None):
        frame = comp._run(dict(action="observe", view="Red"))["frame"]
        result = comp._run(dict(action="module", module=module, target=target, frame=frame))
        settle()
        return result

    action("Volumes")
    display = source.GetDisplayNode()
    display.SetWindowLevel(1800, 400)
    settle()
    action("Volumes")
    assert abs(display.GetWindow() - 100) < 1 and abs(display.GetLevel() - 50) < 1
    action("SegmentEditor", "skull")
    action("SegmentEditor", "hematoma_candidate")
    measurements = action("SegmentStatistics")["measurements"]
    for target, truth in [("skull", skull), ("hematoma_candidate", lesion)]:
        node, seg, _ = comp.ct.nodes[target]
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(node, seg, source).astype(bool)
        dice = 2 * (mask & truth).sum() / (mask.sum() + truth.sum())
        volume = measurements[target]["mask_ml"]
        print("Phantom", target, "Dice", float(dice), "mask_ml", volume, flush=True)
        assert dice > 0.97
        assert abs(volume - mask.sum() * np.prod(spacing) / 1000) < 0.001
    mask[10, 92, 96] = True
    slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), node, seg, source)
    assert not comp.ct.owned()
    try:
        comp.undo()
        raise AssertionError("manual change overwritten")
    except ValueError:
        pass
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    print("PASS phantom, ambiguous targets and manual protection", flush=True)


if __name__ == "__main__":
    assert slicer.app.testingEnabled()
    try:
        run("ICH-ADAPT2")
        slicer.mrmlScene.Clear(0)
        run("CTBrain")
        slicer.mrmlScene.Clear(0)
        phantom()
        slicer.util.exit(0)
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
