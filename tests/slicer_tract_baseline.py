"""Independent CPU baseline from the public tutorial DWI. Run with Slicer's --python-script."""

import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import slicer
from vtk.util.numpy_support import vtk_to_numpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "slicer_extension/DMRIAgentSlicer"))
from DMRIAgentLib import tract_bridge  # noqa: E402

DIR = ROOT / ".cache/tractcloud/bridge"
DIR.mkdir(exist_ok=True, parents=True)
DATA = ROOT / ".cache/book-audit"
timings = {}
report = {
    "ok": False,
    "seconds": timings,
    "method": "SlicerDMRI CPU WLS tensor, 2 mm seeding grid",
}
scene = slicer.mrmlScene


def cli(name, **params):
    start = time.perf_counter()
    node = slicer.cli.runSync(
        getattr(slicer.modules, name), None, params, update_display=False
    )
    timings[name] = round(time.perf_counter() - start, 4)
    assert node.GetStatusString() == "Completed", node.GetErrorText()


def track():
    assert scene.GetNumberOfNodesByClass("vtkMRMLFiberBundleNode") == 0
    start = time.perf_counter()
    dwi = slicer.util.loadVolume(str(DATA / "fixtures/dwi.nhdr"), {"show": False})
    assert dwi.IsA("vtkMRMLDiffusionWeightedVolumeNode")
    timings["dwi_load"] = round(time.perf_counter() - start, 4)
    new = scene.AddNewNodeByClass
    base = new("vtkMRMLScalarVolumeNode")
    mask = new("vtkMRMLLabelMapVolumeNode")
    tensor = new("vtkMRMLDiffusionTensorVolumeNode")
    fit = new("vtkMRMLScalarVolumeNode")
    fb = new("vtkMRMLFiberBundleNode")
    cli(
        "diffusionweightedvolumemasking",
        inputVolume=dwi.GetID(),
        outputBaseline=base.GetID(),
        thresholdMask=mask.GetID(),
        baselineBValueThreshold=100,
        removeIslands=True,
    )
    cli(
        "dwitodtiestimation",
        inputVolume=dwi.GetID(),
        inputMaskVolume=mask.GetID(),
        outputTensor=tensor.GetID(),
        outputBaseline=fit.GetID(),
        estimationMethod="WLS",
        ShiftNegativeEigenvalues=True,
    )
    cli(
        "tractographylabelmapseeding",
        InputVolume=tensor.GetID(),
        InputROI=mask.GetID(),
        OutputFibers=fb.GetID(),
        ClTh=0.3,
        ThresholdMode="FractionalAnisotropy",
        StoppingValue=0.25,
        StoppingCurvature=0.70,
        IntegrationStepLength=0.5,
        MinimumLength=20.0,
        MaximumLength=800.0,
        ROIlabel=1,
        UseIndexSpace=False,
        SeedSpacing=2.0,
        RandomGrid=False,
    )
    timings["dwi_to_whole_brain"] = round(time.perf_counter() - start, 4)
    report["lines"] = fb.GetPolyData().GetNumberOfLines()
    assert report["lines"] > 0
    original = slicer.util.loadFiberBundle(
        str(DATA / "diffusion/WholeBrain-Fibers.vtp")
    )
    ref = slicer.util.loadLabelVolume(
        str(DATA / "diffusion/BrainMask.nrrd"), {"show": False}
    )

    def coordinates(node):
        poly = node.GetPolyData()
        return vtk_to_numpy(poly.GetPoints().GetData())[
            vtk_to_numpy(poly.GetLines().GetConnectivityArray())
        ]

    report["same_point_sequence"] = np.array_equal(
        coordinates(fb), coordinates(original)
    )
    report["same_mask"] = np.array_equal(
        slicer.util.arrayFromVolume(mask), slicer.util.arrayFromVolume(ref)
    )
    args = original.GetID(), ref.GetID(), str(DIR)
    stamp = tract_bridge.snapshot(*args)
    np.save(DIR / "selected.npy", np.array([3, 5, 9]))
    result = tract_bridge.materialize(*args, stamp, "Test", "both", 3)
    assert result["node_id"] and result["visible"]
    original.GetPolyData().Modified()
    try:
        tract_bridge.materialize(*args, stamp, "Test", "both", 3)
    except ValueError as err:
        assert "changed" in str(err)
    else:
        raise AssertionError("Expected stale selection refusal")
    report["stale_guard"] = report["ok"] = True


if __name__ == "__main__":
    try:
        track()
    except Exception:
        report["error"] = traceback.format_exc()
    finally:
        (DIR / "timing.json").write_text(json.dumps(report, indent=2))
        slicer.util.exit(0 if report["ok"] else 1)
