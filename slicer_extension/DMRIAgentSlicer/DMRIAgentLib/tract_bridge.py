"""Local Slicer side of TractCloud. Only the isolated worker imports torch."""

import hashlib
import json
from pathlib import Path

from .tract_selection import _copy_lines, _node, _world_matrix


def _digest(*arrays):
    import numpy as np

    h = hashlib.sha256()
    for array in arrays:
        data = np.ascontiguousarray(array)
        h.update(repr((data.dtype.str, data.shape)).encode())
        h.update(memoryview(data).cast("B"))
    return h.hexdigest()


def _dwi_digest(dwi):
    import slicer
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy

    if not dwi.GetImageData() or dwi.GetTransformNodeID():
        raise ValueError("Expected DWI in native coordinates")
    matrix, frame = vtk.vtkMatrix4x4(), vtk.vtkMatrix4x4()
    dwi.GetIJKToRASMatrix(matrix)
    dwi.GetMeasurementFrameMatrix(frame)
    gradients, b = dwi.GetDiffusionGradients(), dwi.GetBValues()
    if not gradients or not b:
        raise ValueError("Missing DWI gradients or b values")
    return _digest(
        slicer.util.arrayFromVolume(dwi),
        vtk_to_numpy(gradients),
        vtk_to_numpy(b),
        slicer.util.arrayFromVTKMatrix(matrix),
        slicer.util.arrayFromVTKMatrix(frame),
        dwi.GetImageData().GetExtent(),
    )


def _check_pair(source, ref):
    if (
        source.GetAttribute("SlicerAgent.tract")
        or source.GetAttribute("SlicerAgent.selection")
        or source.GetNodeReferenceID("SlicerAgent.source")
    ):
        raise ValueError("A selected subset cannot be used as whole-brain input")
    expected = source.GetNodeReferenceID("SlicerAgent.brainMask")
    if expected and expected != ref.GetID():
        raise ValueError("The supplied mask is not paired with this whole-brain node")
    source_dwi = source.GetNodeReferenceID("SlicerAgent.dwi")
    mask_dwi = ref.GetNodeReferenceID("SlicerAgent.dwi")
    if source_dwi and mask_dwi and source_dwi != mask_dwi:
        raise ValueError("Fiber bundle and mask belong to different DWI nodes")
    # Older and externally imported bundles need not have a recorded DWI.
    signature = source.GetAttribute("SlicerAgent.dwiSignature")
    if signature:
        if not expected or not source_dwi or mask_dwi != source_dwi:
            raise ValueError(
                "Incomplete tracking references. Rebuild from the original DWI."
            )
        dwi = _node(source_dwi, "vtkMRMLDiffusionWeightedVolumeNode")
        if signature != _dwi_digest(dwi):
            raise ValueError(
                "DWI changed since tracking. Rebuild from the updated DWI."
            )
    return [expected, source_dwi, mask_dwi, signature]


def _check_overlap(positions, world, raw, affine):
    """Reject gross misalignment for every atlas class before doing inference."""
    import numpy as np

    if not np.isfinite(affine).all() or np.linalg.matrix_rank(affine) != 4:
        raise ValueError("Invalid reference transform")
    local = np.linalg.solve(affine, world)
    sample = positions[:: max(1, len(positions) // 8192)]
    ijk = np.rint(sample @ local[:3, :3].T + local[:3, 3])
    valid = ((ijk >= 0) & (ijk < raw.shape[::-1])).all(axis=1)
    inside = raw[tuple(ijk[valid, ::-1].astype(np.intp).T)]
    if len(sample) == 0 or np.count_nonzero(inside) < len(sample) * 0.5:
        raise ValueError(
            "Insufficient overlap with brain mask. Check subject, RAS/LPS and registration."
        )


def _inputs(source_id, reference_id):
    import slicer
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy

    source = _node(source_id, "vtkMRMLFiberBundleNode")
    ref = _node(reference_id, "vtkMRMLLabelMapVolumeNode")
    pairing = _check_pair(source, ref)
    poly = source.GetPolyData()
    image = ref.GetImageData()
    if not poly or poly.GetNumberOfLines() < 200 or not poly.GetNumberOfPoints():
        raise ValueError("A whole-brain tractogram with at least 200 lines is required")
    if (
        not image
        or not image.GetNumberOfPoints()
        or image.GetNumberOfScalarComponents() != 1
    ):
        raise ValueError("Expected a binary whole-brain labelmap")
    grid = vtk.vtkMatrix4x4()
    ref.GetIJKToRASMatrix(grid)
    affine = _world_matrix(ref) @ slicer.util.arrayFromVTKMatrix(grid)
    affine[:3, 3] += affine[:3, :3] @ image.GetExtent()[::2]
    world = _world_matrix(source)
    lines = poly.GetLines()
    stamp = {
        "pairing": pairing,
        "digest": _digest(
            vtk_to_numpy(poly.GetPoints().GetData()),
            vtk_to_numpy(lines.GetConnectivityArray()),
            vtk_to_numpy(lines.GetOffsetsArray()),
            slicer.util.arrayFromVolume(ref),
        ),
        "source": source.GetAddressAsString(""),
        "reference": ref.GetAddressAsString(""),
        "poly": poly.GetMTime(),
        "image": image.GetMTime(),
        "count": poly.GetNumberOfLines(),
        "world": world.tolist(),
        "affine": affine.tolist(),
    }
    return source, ref, stamp


def snapshot(source_id, reference_id, folder):
    """Serialize only RAS geometry and a reference mask, never names or tensors."""
    import numpy as np
    import slicer
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

    source, ref, stamp = _inputs(source_id, reference_id)
    poly = source.GetPolyData()
    raw = slicer.util.arrayFromVolume(ref)
    if not np.all((raw == 0) | (raw == 1)) or not np.any(raw):
        raise ValueError("Use a nonempty 0/1 whole-brain labelmap")
    np.savez(Path(folder) / "mask.npz", mask=raw.astype(bool), affine=stamp["affine"])
    out = vtk.vtkPolyData()
    out.SetLines(poly.GetLines())
    points = vtk.vtkPoints()
    world = np.asarray(stamp["world"])
    positions = vtk_to_numpy(poly.GetPoints().GetData())
    _check_overlap(positions, world, raw, np.asarray(stamp["affine"]))
    ras = positions @ world[:3, :3].T + world[:3, 3]
    points.SetData(numpy_to_vtk(np.ascontiguousarray(ras), deep=False))
    out.SetPoints(points)
    space = vtk.vtkStringArray()
    space.SetName("SPACE")
    space.InsertNextValue("RAS")
    out.GetFieldData().AddArray(space)
    writer = vtk.vtkXMLPolyDataWriter()
    writer.SetInputData(out)
    writer.SetCompressorTypeToNone()
    writer.SetFileName(str(Path(folder) / "world.vtp"))
    if not writer.Write():
        raise RuntimeError("Could not prepare RAS geometry")
    return stamp


def _geometry_readback(source, output, indices, world, midline):
    """Verify actual MRML lines, not just the classifier's count or display state."""
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy

    def geometry(node):
        poly = node.GetPolyData()
        return (
            vtk_to_numpy(poly.GetPoints().GetData()),
            vtk_to_numpy(poly.GetLines().GetConnectivityArray()),
            vtk_to_numpy(poly.GetLines().GetOffsetsArray()),
        )

    points, ids, offsets = geometry(output)
    src, src_ids, src_offsets = geometry(source)
    sizes = np.diff(offsets)
    if (
        not np.array_equal(sizes, np.diff(src_offsets)[indices])
        or np.any(sizes < 2)
        or not np.array_equal(_world_matrix(output), world)
    ):
        raise ValueError("Streamline topology or transform changed during extraction")
    # Compare each selected line including its original point order. Bound
    # temporary memory independently of the full input tractogram.
    bounds_min = np.full(3, np.inf)
    bounds_max = -bounds_min
    centroid_sum = np.zeros(3)
    sides = dict(left=0, right=0, near_plane=0)
    for first in range(0, len(indices), 1024):
        batch = indices[first : first + 1024]
        off = offsets[first : first + len(batch) + 1]
        local = np.arange(off[0], off[-1])
        original = local + np.repeat(src_offsets[batch] - off[:-1], np.diff(off))
        xyz = points[ids[local]]
        if not np.array_equal(xyz, src[src_ids[original]]):
            raise ValueError(
                "Output coordinates differ from selected source streamlines"
            )
        ras = xyz @ world[:3, :3].T + world[:3, 3]
        bounds_min = np.minimum(bounds_min, ras.min(axis=0))
        bounds_max = np.maximum(bounds_max, ras.max(axis=0))
        starts = off[:-1] - off[0]
        centroid_sum += (
            np.add.reduceat(ras, starts, axis=0) / np.diff(off)[:, None]
        ).sum(axis=0)
        if midline:
            a, b = ras[starts], ras[off[1:] - off[0] - 1]
            x = np.where(a[:, 2] > b[:, 2], a[:, 0], b[:, 0]) - midline["r_mm"]
            clear = abs(a[:, 2] - b[:, 2]) > 1e-6
            sides["left"] += int(np.sum(clear & (x < -midline["margin_mm"])))
            sides["right"] += int(np.sum(clear & (x > midline["margin_mm"])))
    summary = {
        "matches_selected_source_lines": True,
        "bounds_ras_mm": np.column_stack((bounds_min, bounds_max)).round(2).tolist(),
        "mean_line_center_ras_mm": (centroid_sum / len(indices)).round(2).tolist(),
    }
    if midline:
        sides["near_plane"] = len(indices) - sides["left"] - sides["right"]
        summary["superior_endpoints"] = sides
    return summary


def materialize(
    source_id, reference_id, folder, stamp, bundle, side, count, midline=None
):
    import numpy as np
    import slicer

    source, ref, current = _inputs(source_id, reference_id)
    if stamp != current:
        raise ValueError(
            "Source or reference changed during classification. No node created."
        )
    indices = np.load(Path(folder) / "selected.npy", allow_pickle=False)
    if (
        indices.ndim != 1
        or indices.dtype.kind != "i"
        or not len(indices)
        or len(indices) != count
        or indices.min() < 0
        or indices.max() >= stamp["count"]
        or np.any(np.diff(indices) <= 0)
    ):
        raise ValueError("Invalid streamline selection")
    signature = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()

    def readback(node, reused):
        poly = node.GetPolyData()
        display = node.GetLineDisplayNode()
        if (
            not poly
            or not poly.GetPoints()
            or poly.GetNumberOfLines() != count
            or not display
            or not display.GetVisibility()
        ):
            raise ValueError("The candidate geometry or visibility changed")
        geometry = _geometry_readback(
            source, node, indices, np.asarray(stamp["world"]), midline
        )
        if side != "both" and geometry.get("superior_endpoints", {}).get(side) != count:
            raise ValueError("Candidate side conflicts with superior endpoint readback")
        if _inputs(source_id, reference_id)[2] != stamp:
            raise RuntimeError("Input changed while materializing the candidate")
        return {
            "readback": geometry,
            "reused_output": reused,
            "node_id": node.GetID(),
            "name": node.GetName(),
            "visible": True,
            "points": poly.GetNumberOfPoints(),
            "verified_lines": poly.GetNumberOfLines(),
        }

    # Never overwrite a user's edits or visibility choice. Only reuse a visible
    # candidate after rechecking all its points against today's selection.
    for candidate in slicer.util.getNodesByClass("vtkMRMLFiberBundleNode"):
        if (
            candidate.GetNodeReferenceID("SlicerAgent.source") == source_id
            and candidate.GetNodeReferenceID("SlicerAgent.brainMask") == reference_id
            and candidate.GetAttribute("SlicerAgent.tract") == bundle
            and candidate.GetAttribute("SlicerAgent.side") == side
            and candidate.GetAttribute("SlicerAgent.selectionStamp") == signature
        ):
            try:
                return readback(candidate, True)
            except ValueError:
                continue

    title = f"{side.title()} {bundle} - TractCloud candidate"
    node_id = _copy_lines(source, indices, title)
    node = slicer.mrmlScene.GetNodeByID(node_id)
    try:
        node.SetNodeReferenceID("SlicerAgent.brainMask", ref.GetID())
        node.SetAttribute("SlicerAgent.tract", bundle)
        node.SetAttribute("SlicerAgent.side", side)
        node.SetAttribute("SlicerAgent.selectionStamp", signature)
        display = node.GetLineDisplayNode()
        display.SetColorModeToSolid()
        display.SetColor(*(0.1, 0.8, 0.98) if side == "right" else (1.0, 0.62, 0.12))
        display.SetLineWidth(2.0)
        display.SetVisibility(True)
        return readback(node, False)
    except Exception:
        slicer.mrmlScene.RemoveNode(node)
        raise


def _tensor_sample(dwi):
    """Conservative eligibility for the bundled single-shell tutorial preset."""
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy

    if dwi.GetTransformNodeID() or not dwi.GetImageData():
        raise ValueError(
            "Expected a DWI in native coordinates without a parent transform"
        )
    n = dwi.GetImageData().GetNumberOfScalarComponents()
    bvals, gradients = dwi.GetBValues(), dwi.GetDiffusionGradients()
    if not bvals or not gradients:
        raise ValueError("Missing DWI gradients or b values")
    b = vtk_to_numpy(bvals).ravel()
    g = vtk_to_numpy(gradients)
    if (
        b.shape != (n,)
        or g.shape != (n, 3)
        or not np.isfinite(b).all()
        or not np.isfinite(g).all()
        or (b < 0).any()
    ):
        raise ValueError("Incomplete DWI gradients or b values")
    shell = b >= 100
    if not (~shell).any() or shell.sum() < 6 or np.max(abs(b[shell] - 1000)) > 100:
        raise ValueError(
            "Preset requires baseline and a single shell at b=1000 ±100. Use a matched tracking protocol."
        )
    if np.any(np.linalg.norm(g[shell], axis=1) < 1e-6):
        raise ValueError("Zero direction in a diffusion-weighted measurement")
    x, y, z = g[shell].T
    if np.linalg.matrix_rank(np.stack([x * x, y * y, z * z, x * y, y * z, z * x])) < 6:
        raise ValueError("Insufficient independent gradients for tensor fitting")


# Only IDs and input fingerprints are retained for the most recent tracking.
_prepared = None


def prepare_dwi(dwi_id):
    """Run the documented SlicerDMRI CPU preset and keep reusable inputs."""
    import time
    import slicer

    global _prepared
    dwi = _node(dwi_id, "vtkMRMLDiffusionWeightedVolumeNode")
    _tensor_sample(dwi)
    signature = _dwi_digest(dwi)
    if _prepared:
        previous, stamp = _prepared
        if previous["dwi_id"] == dwi_id and stamp["pairing"][-1] == signature:
            try:
                current = _inputs(previous["source_id"], previous["reference_id"])[2]
            except ValueError:
                current = None
            if current == stamp:
                return dict(previous, seconds={}, reused=True)
    scene = slicer.mrmlScene
    created, times = [], {}
    keep = []

    def add(cls, name):
        node = scene.AddNewNodeByClass(cls, scene.GenerateUniqueName(name))
        if not node:
            raise ValueError("Check that SlicerDMRI is installed")
        created.append(node)
        return node

    def run(name, **parameters):
        start = time.perf_counter()
        cli = slicer.cli.runSync(
            getattr(slicer.modules, name), None, parameters, update_display=False
        )
        try:
            if cli.GetStatusString() != "Completed":
                raise ValueError(f"{name} failed. Review the Slicer application log.")
            times[name] = round(time.perf_counter() - start, 4)
        finally:
            scene.RemoveNode(cli)

    try:
        base = add("vtkMRMLScalarVolumeNode", "Tracking baseline")
        mask = add("vtkMRMLLabelMapVolumeNode", "BrainMask")
        tensor = add("vtkMRMLDiffusionTensorVolumeNode", "Tracking tensor WLS")
        fit = add("vtkMRMLScalarVolumeNode", "Tensor baseline")
        bundle = add("vtkMRMLFiberBundleNode", "WholeBrain")
        run(
            "diffusionweightedvolumemasking",
            inputVolume=dwi_id,
            outputBaseline=base.GetID(),
            thresholdMask=mask.GetID(),
            baselineBValueThreshold=100,
            removeIslands=True,
        )
        run(
            "dwitodtiestimation",
            inputVolume=dwi_id,
            inputMaskVolume=mask.GetID(),
            outputTensor=tensor.GetID(),
            outputBaseline=fit.GetID(),
            estimationMethod="WLS",
            ShiftNegativeEigenvalues=True,
        )
        run(
            "tractographylabelmapseeding",
            InputVolume=tensor.GetID(),
            InputROI=mask.GetID(),
            OutputFibers=bundle.GetID(),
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
        bundle.SetNodeReferenceID("SlicerAgent.brainMask", mask.GetID())
        bundle.SetAttribute("SlicerAgent.dwiSignature", signature)
        for node in (mask, bundle):
            node.SetNodeReferenceID("SlicerAgent.dwi", dwi_id)
            node.SetDisplayVisibility(False)
        stamp = _inputs(bundle.GetID(), mask.GetID())[2]
        record = dict(
            reused=False,
            dwi_id=dwi_id,
            source_id=bundle.GetID(),
            reference_id=mask.GetID(),
            method="SlicerDMRI WLS, FA 0.30/0.25, regular 2 mm grid, integration 0.5 mm",
            seconds=times,
        )
        _prepared = record, stamp
        keep = [bundle, mask]
        return record
    finally:
        for node in reversed(created):
            if node not in keep and node.GetScene() == scene:
                scene.RemoveNode(node)
