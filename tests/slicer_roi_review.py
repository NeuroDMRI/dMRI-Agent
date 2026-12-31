"""Reproduce the public ICH-ADAPT2 comparison after flash_ct.py --live --roi/--grow --ich.

Run only in a fresh --testing instance. No model or network access. Never execute code
from the request log. Reuse points only after verifying the sample and rendered pixels.
"""

import base64
import json
import os
from pathlib import Path
import re
import sys
import traceback

import numpy as np
from scipy import ndimage as ndi
import slicer
import vtk
from vtk.util.numpy_support import vtk_to_numpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from slicer_computer_probe import ROOT, SlicerComputer, settle, setup
from DMRIAgentLib.ct_reconstruction import CTDrafts
from DMRIAgentLib.seed_growth import seed_masks

OUT = ROOT / ".cache"
BUNDLE = OUT / "ICH-ADAPT2-ROI-review.mrb"


def refine(image, roi, spacing):
    """Illustrative local intensity filter on this sample only. No reference labels."""
    # Limit expansion to a 6 mm band around the visual ROI. The intensity bounds
    # are from this project's ICH-ADAPT2 experiment, not general CT parameters.
    near = ndi.distance_transform_edt(~roi, sampling=spacing) <= 6
    away_from_bone = ndi.distance_transform_edt(image < 160, sampling=spacing) >= 3
    smooth = ndi.gaussian_filter(np.clip(image, -50, 110).astype(np.float32), 0.8 / np.array(spacing))
    valid = near & away_from_bone & (image >= 44) & (image <= 105) & (smooth >= 48) & (smooth <= 100)
    labels, count = ndi.label(valid)
    if not count or not valid[roi].any():
        raise ValueError("No candidate inside the visual contour")
    # Keep the component that overlaps the proposed region most.
    best = np.bincount(labels[roi], minlength=count + 1)[1:].argmax() + 1
    return ndi.binary_fill_holes(ndi.binary_closing(labels == best, iterations=2)) & near & away_from_bone


def pixels(path):
    reader = vtk.vtkPNGReader()
    reader.SetFileName(str(path))
    reader.Update()
    data = reader.GetOutput()
    return data.GetDimensions(), vtk_to_numpy(data.GetPointData().GetScalars()).copy()


def seed_controls(comp, params, baseline):
    """Fixed sample only. Keep number, extent, brush and effect settings constant."""
    import copy

    results = {"flash": baseline}
    # Positions selected visually on the raw CT. No labels are used to choose these points.
    for label in ("target", "background", "both"):
        changes = copy.deepcopy(params)
        assert len(changes["foreground"]) == 3 and len(changes["background"]) == 10
        if label in ("target", "both"):
            changes["foreground"][1:] = [[[570, 535]], [[580, 422]]]
        if label in ("background", "both"):
            changes["background"][:2] = [[[529, 464]], [[552, 606]]]
        frame = comp._run(dict(action="observe", view="Red"))["frame"]
        current = comp._run(dict(action="grow", stage="preview", frame=frame, **changes))
        (OUT / f"seed-control-{label}.png").write_bytes(base64.b64decode(current["png"]))
        results[label] = np.unpackbits(comp.growth["mask"], count=baseline.size).reshape(baseline.shape).astype(bool)
    return results


def seed_locations(params):
    """Check centroids in an independently rendered Slicer view of the marks."""
    (width, height, _), rgb = pixels(OUT / "flash-grow-ich-seeds.png")
    red, green, blue = rgb.reshape(height, width, 3)[::-1].astype(float).transpose(2, 0, 1)
    errors = []
    for key, a, b in (("foreground", green, red), ("background", red, green)):
        row, col = np.nonzero((a > 190) & (a > 1.5 * b) & (a > 1.4 * blue))
        for [(x, y)] in params[key]:
            u, v = x * width // 1000, y * height // 1000
            near = np.hypot(col - u, row - v) < 7
            errors.append(float(np.hypot(col[near].mean() - u, row[near].mean() - v)))
    return errors


def growth_comparison(source, expected, stem="flash-grow-ich"):
    """Reconstruct the model's accepted strokes, ignoring rejected or stale requests."""
    receipt = json.loads((OUT / f"{stem}.json").read_text())
    np.testing.assert_array_equal(pixels(OUT / f"{stem}-before.png")[1], expected)
    comp = SlicerComputer()
    current = comp._run(dict(action="observe", view="Red"))
    first = None
    for step in receipt["tools"]:
        if step.get("committed") is not False:
            continue
        current = comp._run(dict(action="grow", frame=current["frame"], **step["request"]))
        assert current["candidate_voxels"] == step["candidate_voxels"]
        if first is None:
            (OUT / f"{stem}-first.png").write_bytes(base64.b64decode(current["png"]))
            first = np.unpackbits(comp.growth["mask"], count=source.GetImageData().GetNumberOfPoints())
    params = comp.growth["params"]
    widget = slicer.app.layoutManager().sliceWidget("Red")
    fg, bg, _ = seed_masks(widget, source, current, params)
    comp._run(dict(action="grow", stage="apply", frame=current["frame"]))
    final = comp._mask()
    assert final.sum() == receipt["check"]["voxels"] and final.sum() == final[20].sum()
    slicer.mrmlScene.RemoveNode(comp.draft)
    settle()
    controls = {}
    if stem == "flash-grow-ich" and os.environ.get("SLICER_AGENT_SEED_CONTROLS"):
        controls = seed_controls(comp, params, final)
    return first.reshape(final.shape), final, fg, bg, params, controls


def review():
    if not slicer.app.testingEnabled():
        raise RuntimeError("Run only in a new --testing process")
    os.environ["SLICER_AGENT_SAMPLE"] = "ICH-ADAPT2"
    source, original = setup()
    CTDrafts.show_brain_window(source, (None, [256, 256, 20]))
    settle()
    comp = SlicerComputer()
    before = OUT / "roi-review-source.png"
    before.write_bytes(comp._state("Red")[2])
    expected_size, expected = pixels(OUT / "flash-roi-ich-before.png")
    size, actual = pixels(before)
    assert size == expected_size, (size, expected_size)
    np.testing.assert_array_equal(actual, expected)
    initial, grown, fg, bg, params, controls = growth_comparison(source, expected)
    repeat = None
    if (OUT / "flash-grow-ich-repeat.json").exists():
        _, repeat, fg2, bg2, _, _ = growth_comparison(source, expected, "flash-grow-ich-repeat")
        if controls:
            controls["repeat"] = repeat
    receipt = json.loads((OUT / "flash-roi-ich.json").read_text())
    code = receipt["tools"][1]["request"]["code"]
    points = json.loads(re.search(r"\.polygon\(([\d\[\],\s]+)\)", code)[1])
    frame = comp._run(dict(action="observe", view="Red"))["frame"]
    comp._run(dict(action="polygon", frame=frame, points=points))
    raw = comp._mask()
    assert raw.sum() == receipt["check"]["voxels"] and raw[20].sum() == raw.sum()
    draft = comp.draft
    draft.SetName("ROI comparison - one slice - research only")
    first = comp.segment
    draft.GetSegmentation().GetSegment(first).SetName("01 DeepSeek Flash - visual draft")
    fitted = np.zeros_like(raw)
    fitted[20] = refine(original[20], raw[20], source.GetSpacing()[1::-1])
    second = draft.GetSegmentation().AddEmptySegment("", "02 Local intensity - review", (1.0, 0.64, 0.08))
    slicer.util.updateSegmentBinaryLabelmapFromArray(fitted.astype(np.uint8), draft, second, source)
    display = draft.GetDisplayNode()
    display.SetSegmentVisibility(first, False)
    display.SetSegmentVisibility(second, True)
    display.SetOpacity2DFill(0.45)
    settle()
    (OUT / "flash-roi-ich-local.png").write_bytes(comp._state("Red")[2])
    masks = [(first, raw), (second, fitted)]
    display.SetSegmentVisibility(second, False)
    for title, color, mask in [
        ("03 Grow from seeds - initial", (0.94, 0.34, 0.6), initial),
        ("04 Grow from seeds - revised", (0.12, 0.8, 0.95), grown),
        ("05 Target seeds", (0.02, 1.0, 0.36), fg),
        ("06 Background seeds", (1, 0.14, 0.2), bg),
    ]:
        segment = draft.GetSegmentation().AddEmptySegment("", title, color)
        slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), draft, segment, source)
        display.SetSegmentVisibility(segment, title.startswith(("05", "06")))
        masks.append((segment, mask))
    display.SetOpacity2DFill(1.0)
    settle()
    (OUT / "flash-grow-ich-seeds.png").write_bytes(comp._state("Red")[2])
    if controls:
        report = {"seed_pixel_errors": seed_locations(params), "comparison_only_no_ground_truth": {}}
        for label, mask in controls.items():
            report["comparison_only_no_ground_truth"][label] = {
                "voxels": int(mask.sum()), "outside_orange": int((mask & ~fitted).sum()),
                "missed_orange": int((fitted & ~mask).sum()),
                "dice_with_orange": float(2 * (mask & fitted).sum() / (mask.sum() + fitted.sum())),
            }
        (OUT / "seed-controls.json").write_text(json.dumps(report, indent=2))
        print(report, flush=True)
        extra = draft.GetSegmentation().AddEmptySegment("", "07 Control - two background points moved", (0.65, 0.45, 1))
        slicer.util.updateSegmentBinaryLabelmapFromArray(controls["background"].astype(np.uint8), draft, extra, source)
        masks.append((extra, controls["background"]))
    if repeat is not None:
        for segment, _ in masks:
            display.SetSegmentVisibility(segment, False)
        for title, color, mask in [
            ("08 Flash - interior seeds and native growth", (0.05, 0.82, 0.7), repeat),
            ("09 Interior target strokes", (0.02, 1.0, 0.36), fg2),
            ("10 Nearby background strokes", (1, 0.14, 0.2), bg2),
        ]:
            segment = draft.GetSegmentation().AddEmptySegment("", title, color)
            slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), draft, segment, source)
            display.SetSegmentVisibility(segment, not title.startswith("08"))
            masks.append((segment, mask))
        settle()
        (OUT / "flash-grow-ich-repeat-seeds.png").write_bytes(comp._state("Red")[2])
    display.SetOpacity2DFill(0.45)
    for segment, _ in masks:
        display.SetSegmentVisibility(segment, segment == second)
    slicer.util.selectModule("Segmentations")
    settle()
    assert slicer.util.saveScene(str(BUNDLE))
    # Verify the saved scene in the same isolated process, after a full clear.
    slicer.mrmlScene.Clear(0)
    assert slicer.util.loadScene(str(BUNDLE))
    settle()
    volume = slicer.util.getNode("vtkMRMLScalarVolumeNode*")
    segments = slicer.util.getNode("vtkMRMLSegmentationNode*")
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(volume), original)
    for identifier, target in masks:
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(segments, identifier, volume)
        np.testing.assert_array_equal(mask, target)
        assert bool(segments.GetDisplayNode().GetSegmentVisibility(identifier)) == (identifier == second)
    print("PASS saved and reloaded all masks and original CT", {
        "visual": int(raw.sum()), "local": int(fitted.sum()),
        "initial": int(initial.sum()), "refined": int(grown.sum()),
        "removed": int((raw & ~fitted).sum()), "added": int((fitted & ~raw).sum()),
    }, flush=True)


if __name__ == "__main__":
    try:
        review()
        slicer.util.exit(0)
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
