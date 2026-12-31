"""Run in a fresh Slicer + SlicerDMRI process with --python-script and the book fixtures."""

from pathlib import Path
import json
import os
import sys
import time
import traceback
import unittest

import numpy as np
import slicer
import vtk
from vtk.util.numpy_support import vtk_to_numpy

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("TRACT_PROBE_APP", ROOT))
DATA = ROOT / ".cache/book-audit/diffusion"
OUT = ROOT / "dist/tractography-audit/selection.json"
sys.path[:0] = [
    str(APP / "slicer_extension/DMRIAgentSlicer"),
    str(ROOT),
    str(ROOT / "tests"),
]
from DMRIAgentLib import slicer_agent as sa  # noqa: E402

scene = slicer.mrmlScene
FIBER = "vtkMRMLFiberBundleNode"
result = {
    "slicer": slicer.app.applicationVersion,
    "version": (APP / "VERSION").read_text().strip(),
    "passed": False,
}


def synthetic():
    source = scene.AddNewNodeByClass(FIBER, "Synthetic")
    parent = scene.AddNewNodeByClass("vtkMRMLLinearTransformNode")
    matrix = vtk.vtkMatrix4x4()
    matrix.SetElement(0, 3, 10)
    parent.SetMatrixTransformToParent(matrix)
    source.SetAndObserveTransformNodeID(parent.GetID())
    pts, cells, poly = vtk.vtkPoints(), vtk.vtkCellArray(), vtk.vtkPolyData()
    lines = [
        [(0, 0), (4, 0)],
        [(4, 0), (0, 0)],
        [(-1, 0), (5, 0)],
        [(0, 0), (2, 2), (4, 0)],
        [(0, 2), (4, 2)],
    ]
    for line in lines:
        cells.InsertNextCell(len(line))
        for x, y in line:
            cells.InsertCellPoint(pts.InsertNextPoint(x, y, 0))
    poly.SetPoints(pts)
    poly.SetLines(cells)
    scalars = vtk.vtkIntArray()
    scalars.SetName("TestIndex")
    for i in range(len(lines)):
        scalars.InsertNextValue(i)
    poly.GetCellData().AddArray(scalars)
    source.SetAndObservePolyData(poly)
    label = scene.AddNewNodeByClass("vtkMRMLLabelMapVolumeNode")
    mask = np.zeros((1, 3, 5), dtype=np.uint8)
    mask[0, 0, ::2] = [1, 3, 2]
    mask[0, 2, 2] = 4
    slicer.util.updateVolumeFromArray(label, mask)
    label.SetOrigin(10, 0, 0)
    a, b, mid, veto = [(label.GetID(), i) for i in range(1, 5)]
    before = scene.GetNumberOfNodesByClass(FIBER)
    cases = {}
    for key, kwargs, expected in [
        ("through", {"include": [a, b]}, 4),
        ("ends", {"endpoints": [a, b]}, 3),
        ("empty", {"include": [mid], "exclude": [mid]}, 0),
        ("veto", {"endpoints": [a, b], "exclude": [veto]}, 2),
    ]:
        receipt = sa.select_fibers(source, preview=True, **kwargs)
        assert receipt["selected_lines"] == expected and receipt["ok"] == bool(
            expected
        ), receipt
        cases[key] = receipt["selected_lines"]
    no_hit = sa.select_fibers(source, include=[mid], exclude=[mid])
    assert not no_hit["ok"] and not no_hit["output_id"]
    for kwargs in [{}, {"include": [(label, 20)]}, {"endpoints": [a]}]:
        try:
            sa.select_fibers(source, **kwargs)
        except ValueError:
            continue
        raise AssertionError("Accepted invalid selection")
    assert scene.GetNumberOfNodesByClass(FIBER) == before
    receipt = sa.select_fibers(
        source.GetID(), include=[mid], endpoints=[b, a], exclude=[veto]
    )
    node = scene.GetNodeByID(receipt["output_id"])
    assert node.GetTransformNodeID() == parent.GetID()
    cell_ids = vtk_to_numpy(node.GetPolyData().GetCellData().GetArray("TestIndex"))
    assert list(cell_ids) == [0, 1] and poly.GetNumberOfLines() == len(lines)
    result["synthetic"] = dict(
        cases, combined_ids=cell_ids.tolist(), transform_preserved=True
    )


def geometry_counts(node):
    # Count the full sequence of coordinates for each line, including duplicates.
    from collections import Counter

    poly = node.GetPolyData()
    cells = poly.GetLines()
    offsets = vtk_to_numpy(cells.GetOffsetsArray())
    ids = vtk_to_numpy(cells.GetConnectivityArray())
    xyz = vtk_to_numpy(poly.GetPoints().GetData())[ids].astype(np.float64)
    xyz[xyz == 0] = 0  # canonical signed zero
    return Counter(
        min(xyz[i:j].tobytes(), xyz[i:j][::-1].tobytes())
        for i, j in zip(offsets[:-1], offsets[1:])
    )


def native_checks(label, source, selected_node):
    def execute(module, params, output):
        node = scene.AddNewNodeByClass(FIBER, "Native check")
        params[output] = node.GetID()
        status = slicer.cli.runSync(module, None, params, update_display=False)
        assert status.GetStatusString() == "Completed", status.GetErrorText()
        assert node.GetPolyData() and node.GetPolyData().GetNumberOfLines() > 0
        return node

    checks = result["native"] = {}
    tensor = slicer.util.loadVolume(str(DATA / "WLS-DTI.nrrd"), {"show": False})
    assert tensor.IsA("vtkMRMLDiffusionTensorVolumeNode")
    seeded = execute(
        slicer.modules.tractographylabelmapseeding,
        {
            "InputVolume": tensor.GetID(),
            "InputROI": label.GetID(),
            "ROIlabel": 1,
            "ThresholdMode": "FractionalAnisotropy",
            "ClTh": 0.30,
            "StoppingValue": 0.25,
            "StoppingCurvature": 0.70,
            "IntegrationStepLength": 0.5,
            "MinimumLength": 20.0,
            "MaximumLength": 800.0,
            "UseIndexSpace": False,
            "SeedSpacing": 2.0,
            "RandomGrid": False,
        },
        "OutputFibers",
    )
    hits = sa.select_fibers(seeded, include=[(label, 1)], preview=True)
    checks["seeded_lines"] = hits["input_lines"]
    checks["seeded_lines_crossing_proxy"] = hits["selected_lines"]
    assert hits["input_lines"] == hits["selected_lines"]
    checks["sampled_selection_by_mm"] = sampled = {}
    expected = geometry_counts(selected_node)
    checks["identical_lines_by_mm"] = identical = {}
    for step in (0.3, 0.05):
        bundle = execute(
            slicer.modules.fiberbundlelabelselect,
            {
                "InputLabel_A": label.GetID(),
                "InputFibers": source.GetID(),
                "PassLabel": "1",
                "PassOperation": "AND",
                "SamplingDistance": step,
            },
            "OutputFibers",
        )
        sampled[str(step)] = bundle.GetPolyData().GetNumberOfLines()
        observed = geometry_counts(bundle)
        identical[str(step)] = sum((observed & expected).values())
    checks["fine_geometry_identical"] = observed == expected


def public():
    label = slicer.util.loadLabelVolume(
        str(DATA / "PROXY-FA-label.nrrd"), {"show": False}
    )
    seg = slicer.util.loadSegmentation(str(DATA / "PROXY-Sagittal.seg.nrrd"))
    source = slicer.util.loadFiberBundle(str(DATA / "WholeBrain-Fibers.vtp"))
    start = time.perf_counter()
    selected = sa.select_fibers(source, include=[(label, 1)], name="Proxy ROI")
    seconds = round(time.perf_counter() - start, 4)
    result["public"] = {
        "selection": selected,
        "selection_seconds": seconds,
        "roi": "Computational proxy only. Anatomy unverified.",
    }
    assert selected["ok"]
    segment = (seg, seg.GetSegmentation().GetNthSegmentID(0))
    repeat = sa.select_fibers(source, include=[segment], preview=True)
    rejected = sa.select_fibers(source, exclude=[(label, 1)], preview=True)
    result["public"].update(
        segment_matches=repeat["selected_lines"], complement=rejected["selected_lines"]
    )
    assert repeat["selected_lines"] == selected["selected_lines"]
    assert (
        rejected["selected_lines"] + selected["selected_lines"]
        == selected["input_lines"]
    )
    output = scene.GetNodeByID(selected["output_id"])
    assert output.GetPolyData().GetNumberOfLines() == selected["selected_lines"]
    assert source.GetPolyData().GetNumberOfLines() == selected["input_lines"]
    assert (
        sa.select_fibers(output, include=[segment], preview=True)["selected_lines"]
        == selected["selected_lines"]
    )
    for i in range(source.GetPolyData().GetPointData().GetNumberOfArrays()):
        name = source.GetPolyData().GetPointData().GetArrayName(i)
        if name:
            array = output.GetPolyData().GetPointData().GetArray(name)
            assert (
                array
                and array.GetNumberOfTuples()
                == output.GetPolyData().GetNumberOfPoints()
            )
    result["public"]["point_arrays"] = (
        output.GetPolyData().GetPointData().GetNumberOfArrays()
    )

    native_checks(label, source, output)


def run():
    assert scene.GetNumberOfNodesByClass(FIBER) == 0
    assert scene.IsNodeClassRegistered(FIBER)
    assert Path(sa.__file__).resolve().is_relative_to(APP.resolve())
    result.update(sa.tractography_capabilities())
    suite = unittest.defaultTestLoader.loadTestsFromName("test_tract_selection")
    tests = unittest.TextTestRunner().run(suite)
    result["geometry_tests"] = tests.testsRun
    assert tests.wasSuccessful() and not tests.skipped
    synthetic()
    public()
    result["passed"] = True


if __name__ == "__main__":
    try:
        run()
    except Exception:
        result["error"] = traceback.format_exc()
    finally:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        OUT.write_text(json.dumps(result, indent=2))
        slicer.util.exit(0 if result["passed"] else 1)
