"""Filter whole streamlines in Slicer. This module never fits or tracks DWI."""


def tractography_capabilities():
    """Inspect this interpreter without installing, importing torch or probing hardware."""
    import importlib.util
    import platform
    import slicer

    return {
        "slicer": slicer.app.applicationVersion,
        "platform": platform.system(),
        "architecture": platform.machine(),
        "fiber_nodes": bool(
            slicer.mrmlScene.IsNodeClassRegistered("vtkMRMLFiberBundleNode")
        ),
        "modules": {
            key: hasattr(slicer.modules, key)
            for key in (
                "tractographylabelmapseeding",
                "fiberbundlelabelselect",
                "ukftractography",
                "tractcloud",
            )
        },
        "packages_found": {
            key: importlib.util.find_spec(key) is not None
            for key in ("torch", "tractcloud")
        },
    }


def _contains(mask, positions):
    import numpy as np

    inside = ((positions >= 0) & (positions < mask.shape[::-1])).all(axis=1)
    x, y, z = np.floor(positions[inside]).astype(np.intp).T
    inside[inside] = mask[z, y, x]
    return inside


def _intersections(mask, a, b, lo, hi):
    """Test positive-length intervals between successive voxel faces.

    Coordinates use voxel corners. Only grid planes inside the foreground
    bounding box, including its two outer faces, can change the answer.
    """
    import numpy as np

    lower, upper = np.minimum(a, b), np.maximum(a, b)
    first = np.maximum(np.floor(lower) + 1, lo)
    stop = np.minimum(np.ceil(upper), hi + 1)
    counts = np.maximum(0, stop - first).astype(np.intp)
    width = counts.max(axis=0)
    if len(a) > 1 and len(a) * (2 + width.sum()) > 512_000:
        # A long sparse line should not inflate the entire block's workspace.
        mid = len(a) // 2
        return np.concatenate(
            (
                _intersections(mask, a[:mid], b[:mid], lo, hi),
                _intersections(mask, a[mid:], b[mid:], lo, hi),
            )
        )
    t = np.ones((len(a), 2 + width.sum()))
    t[:, 0] = 0
    delta = b - a
    start = 1
    for axis, n in enumerate(width):
        if n:
            index = np.arange(n)
            np.divide(
                first[:, axis, None] + index - a[:, axis, None],
                delta[:, axis, None],
                out=t[:, start : start + n],
                where=index < counts[:, axis, None],
            )
            start += n
    t.sort(axis=1)
    rows, cols = np.nonzero(np.diff(t, axis=1) > 1e-12)
    mid = (t[rows, cols] + t[rows, cols + 1]) * 0.5
    hits = np.zeros(len(a), dtype=bool)
    hits[rows[_contains(mask, a[rows] + mid[:, None] * delta[rows])]] = True
    return hits


def _matches(points, offsets, mask, affine, *, endpoints=False, connectivity=None):
    """Map packed polylines into a zero-based voxel-center grid, in batches."""
    import numpy as np

    def corners(index):
        p = points[index if connectivity is None else connectivity[index]]
        return p @ affine[:3, :3].T + (affine[:3, 3] + 0.5)

    if endpoints:
        ends = np.column_stack((offsets[:-1], offsets[1:] - 1))
        return _contains(mask, corners(ends.ravel())).reshape(-1, 2)

    hits = np.zeros(len(offsets) - 1, dtype=bool)
    if not mask.any():
        return hits
    bounds = [np.flatnonzero(mask.any(axis=axes)) for axes in ((0, 1), (0, 2), (1, 2))]
    lo = np.array([axis[0] for axis in bounds])
    hi = np.array([axis[-1] + 1 for axis in bounds])
    for start in range(0, offsets[-1] - 1, 32768):
        xyz = corners(slice(start, start + 32769))
        a, b = xyz[:-1], xyz[1:]
        keep = ((np.minimum(a, b) < hi) & (np.maximum(a, b) >= lo)).all(axis=1)
        keep &= (a != b).any(axis=1)
        # Never interpolate a link between the end of one line and the next.
        ends = offsets[
            np.searchsorted(offsets, start, side="right") : np.searchsorted(
                offsets, start + len(a), side="right"
            )
        ]
        keep[ends - start - 1] = False
        if keep.any():
            passed = _intersections(mask, a[keep], b[keep], lo, hi)
            indices = start + np.flatnonzero(keep)[passed]
            hits[np.searchsorted(offsets, indices, side="right") - 1] = True
    return hits


def _node(ref, *classes):
    import slicer

    scene = slicer.mrmlScene
    node = scene.GetNodeByID(ref) if isinstance(ref, str) else ref
    if (
        not node
        or not any(node.IsA(cls) for cls in classes)
        or node.GetScene() != scene
        or scene.GetNodeByID(node.GetID()) != node
    ):
        raise ValueError(
            "Expected a loaded " + " or ".join(classes) + " or its MRML ID"
        )
    return node


def _world_matrix(node):
    import numpy as np
    import slicer
    import vtk

    matrix = vtk.vtkMatrix4x4()
    parent = node.GetParentTransformNode()
    if node.GetTransformNodeID() and not parent:
        raise ValueError("Unresolved parent transform")
    if parent and not parent.GetMatrixTransformToWorld(matrix):
        raise ValueError(
            "Nonlinear transforms require a verified common space before selection"
        )
    world = slicer.util.arrayFromVTKMatrix(matrix)
    if not np.isfinite(world).all() or np.linalg.matrix_rank(world) < 4:
        raise ValueError("Invalid parent transform")
    return world


def _region(spec, source_world):
    """Resolve one explicit positive label or one binary segment without conversion."""
    import numpy as np
    import slicer
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy

    ref, key = spec
    node = _node(ref, "vtkMRMLLabelMapVolumeNode", "vtkMRMLSegmentationNode")
    grid = vtk.vtkMatrix4x4()
    if node.IsA("vtkMRMLSegmentationNode"):
        if (
            not isinstance(key, str)
            or not key
            or not node.GetSegmentation().GetSegment(key)
        ):
            raise ValueError("Specify a valid segment ID")
        image = slicer.vtkOrientedImageData()
        if not node.GetBinaryLabelmapRepresentation(key, image):
            raise ValueError("A binary labelmap representation is required")
        image.GetImageToWorldMatrix(grid)
    else:
        if type(key) is not int or key <= 0:
            raise ValueError("Specify a positive label value")
        image = node.GetImageData()
        node.GetIJKToRASMatrix(grid)
    if (
        not image
        or not image.GetNumberOfPoints()
        or image.GetNumberOfScalarComponents() != 1
    ):
        raise ValueError("Empty or non-scalar ROI")
    voxels = vtk_to_numpy(image.GetPointData().GetScalars()).reshape(
        image.GetDimensions()[::-1]
    )
    mask = voxels == key if isinstance(key, int) else voxels != 0
    if not mask.any():
        raise ValueError("ROI is empty or the requested label is absent")
    ijk_world = _world_matrix(node) @ slicer.util.arrayFromVTKMatrix(grid)
    if not np.isfinite(ijk_world).all() or np.linalg.matrix_rank(ijk_world) < 4:
        raise ValueError("Invalid ROI geometry")
    affine = np.linalg.solve(ijk_world, source_world)
    affine[:3, 3] -= image.GetExtent()[::2]
    return mask, affine, (node.GetID(), key)


def _copy_lines(source, chosen, name):
    import slicer
    import vtk

    poly = source.GetPolyData()
    ids = vtk.vtkIdList()
    ids.Allocate(len(chosen))
    skip = poly.GetNumberOfVerts()
    for index in chosen:
        ids.InsertNextId(int(index) + skip)
    extract = vtk.vtkExtractCells()
    extract.SetInputData(poly)
    extract.SetCellList(ids)
    geometry = vtk.vtkGeometryFilter()
    geometry.SetInputConnection(extract.GetOutputPort())
    geometry.MergingOff()
    geometry.Update()
    subset = geometry.GetOutput()
    if len(chosen) == poly.GetNumberOfCells():
        # VTK may pass through original arrays when every cell matches.
        subset = vtk.vtkPolyData()
        subset.DeepCopy(geometry.GetOutput())
    if subset.GetNumberOfLines() != len(chosen):
        raise RuntimeError("VTK did not extract the requested lines")
    scene = slicer.mrmlScene
    output = scene.AddNewNodeByClass(
        "vtkMRMLFiberBundleNode", scene.GenerateUniqueName(name)
    )
    try:
        output.SetAndObservePolyData(subset)
        output.SetNodeReferenceID("SlicerAgent.source", source.GetID())
        output.SetAttribute("SlicerAgent.selection", "1")
        output.SetAndObserveTransformNodeID(source.GetTransformNodeID())
        output.CreateDefaultDisplayNodes()
        output.GetLineDisplayNode().SetVisibility(True)
        return output.GetID()
    except Exception:
        scene.RemoveNode(output)
        raise


def select_fibers(
    source, *, include=(), exclude=(), endpoints=(), name="ROI selection", preview=False
):
    """Require all waypoints, veto any exclusion and match two endpoints either way.

    Each ROI is (labelmap node or ID, label value) or (segmentation node or
    ID, segment ID). With preview=True only counts are returned.
    """
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy

    if any(
        not isinstance(group, (list, tuple)) for group in (include, exclude, endpoints)
    ):
        raise ValueError("Each ROI group must be a list or tuple")
    if not (include or exclude or endpoints) or len(endpoints) not in (0, 2):
        raise ValueError(
            "Specify at least one condition and either zero or two endpoint ROIs"
        )
    if type(preview) is not bool or not isinstance(name, str) or not name.strip():
        raise ValueError("Expected a boolean preview flag and a nonempty output name")
    source = _node(source, "vtkMRMLFiberBundleNode")
    world = _world_matrix(source)
    poly = source.GetPolyData()
    if not poly or not poly.GetNumberOfLines() or not poly.GetNumberOfPoints():
        raise ValueError("The source contains no streamlines")
    lines = poly.GetLines()
    offsets = vtk_to_numpy(lines.GetOffsetsArray())
    ids = vtk_to_numpy(lines.GetConnectivityArray())
    if (
        offsets[0]
        or offsets[-1] != len(ids)
        or np.any(np.diff(offsets) < 2)
        or ids.min() < 0
        or ids.max() >= poly.GetNumberOfPoints()
    ):
        raise ValueError("Invalid streamline connectivity")
    points = vtk_to_numpy(poly.GetPoints().GetData())
    for start in range(0, len(points), 131072):
        if not np.isfinite(points[start : start + 131072]).all():
            raise ValueError("Non-finite streamline coordinates")

    keep = np.ones(len(offsets) - 1, dtype=bool)
    conditions = {}
    for kind, regions in (
        ("include", include),
        ("exclude", exclude),
        ("endpoints", endpoints),
    ):
        conditions[kind] = []
        ends = []
        for spec in regions:
            mask, affine, resolved = _region(spec, world)
            hit = _matches(
                points,
                offsets,
                mask,
                affine,
                endpoints=kind == "endpoints",
                connectivity=ids,
            )
            conditions[kind].append(resolved)
            if kind == "endpoints":
                ends.append(hit)
            else:
                keep &= hit if kind == "include" else ~hit
        if ends:
            a, b = ends
            keep &= (a[:, 0] & b[:, 1]) | (b[:, 0] & a[:, 1])

    chosen = np.flatnonzero(keep)
    receipt = {
        "ok": bool(len(chosen)),
        "source_id": source.GetID(),
        "preview": preview,
        "input_lines": len(keep),
        "selected_lines": len(chosen),
        "conditions": conditions,
        "output_id": None,
    }
    if not len(chosen):
        receipt["error"] = "No matching streamlines. No output created."
    elif not preview:
        receipt["output_id"] = _copy_lines(source, chosen, name.strip())
    return receipt
