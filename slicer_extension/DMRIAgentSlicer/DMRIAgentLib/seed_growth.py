"""Native Segment Editor Grow from seeds on temporary, private segments."""

from __future__ import annotations

from .computer_use import brush, capture, matrix_array, number, require, view_xy, voxel_point


def _marks(strokes):
    require(isinstance(strokes, list) and len(strokes) <= 24, "Use at most 24 strokes per class")
    require(all(isinstance(line, list) and 1 <= len(line) <= 32 for line in strokes),
            "Each stroke is a list of 1..32 XY points")
    return sum(map(len, strokes))


def _native_preview(source, foreground, background, locality):
    """Initialize the actual editor effect. Its own Apply would overwrite the seed segments."""
    import numpy as np
    import slicer

    scene = slicer.mrmlScene
    editor = slicer.qMRMLSegmentEditorWidget()
    node = scene.AddNewNodeByClass("vtkMRMLSegmentationNode", "SlicerAgent seeds")
    parameters = scene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
    impl = None
    try:
        node.CreateDefaultDisplayNodes()
        node.SetReferenceImageGeometryParameterFromVolumeNode(source)
        ids = []
        for name, color, mask in (("Target", (0.08, 0.85, 0.65), foreground),
                                  ("Background", (0.95, 0.25, 0.23), background)):
            segment_id = node.GetSegmentation().AddEmptySegment("", name, color)
            slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), node, segment_id, source)
            ids.append(segment_id)
        editor.setMRMLScene(scene)
        editor.setMRMLSegmentEditorNode(parameters)
        editor.setSegmentationNode(node)
        editor.setSourceVolumeNode(source)
        editor.setCurrentSegmentID(ids[0])
        editor.setActiveEffectByName("Grow from seeds")
        effect = editor.activeEffect()
        require(effect, "Segment Editor Grow from seeds is unavailable")
        impl = effect.self()
        effect.setParameter("SeedLocalityFactor", str(locality))
        impl.preview()
        preview = impl.getPreviewNode()
        require(preview and preview.GetSegmentation().GetSegment(ids[0]), "No native seed preview")
        result = slicer.util.arrayFromSegmentBinaryLabelmap(preview, ids[0], source).astype(bool)
        require(result.shape == foreground.shape and result[foreground].all() and not result[background].any(),
                "Seed classes were not preserved. Check the strokes.")
        return result
    finally:
        try:
            if impl is not None:
                impl.reset()
        finally:
            editor.setActiveEffectByName("")
            editor.setMRMLScene(None)
            editor.deleteLater()
            scene.RemoveNode(parameters)
            scene.RemoveNode(node)


def _overlay(widget, source, mask):
    """Return a viewport with just the candidate added to the scene, then remove it."""
    import numpy as np
    import slicer

    scene = slicer.mrmlScene
    overlay = scene.AddNewNodeByClass("vtkMRMLSegmentationNode", "SlicerAgent temporary preview")
    try:
        overlay.CreateDefaultDisplayNodes()
        overlay.SetReferenceImageGeometryParameterFromVolumeNode(source)
        segment = overlay.GetSegmentation().AddEmptySegment("", "Preview", (0.05, 0.82, 0.7))
        slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), overlay, segment, source)
        overlay.GetDisplayNode().SetOpacity2DFill(0.45)
        return capture(widget.sliceView())[0]
    finally:
        scene.RemoveNode(overlay)


def seed_masks(widget, source, status, request, previous=None):
    """Rasterize non-overlapping strokes in the original volume grid."""
    import numpy as np
    import vtk

    prior = previous["params"] if previous else {}
    params = {}
    for label in ("foreground", "background"):
        extra = request.get(label) or []
        _marks(extra)
        params[label] = prior.get(label, []) + extra
    count = sum(_marks(lines) for lines in params.values())
    require(count <= 128 and all(params.values()), "Provide both target and background strokes, up to 128 points")
    for key, default in (("radius_mm", 1.5), ("locality", 0.0), ("scope", "slice")):
        params[key] = request[key] if request.get(key) is not None else prior.get(key, default)
    radius = number(params["radius_mm"], 0.1, 10)
    params["locality"] = number(params["locality"], 0, 10)
    require(params["scope"] in ("slice", "local_3d"), "Choose slice or local_3d")
    grid = vtk.vtkMatrix4x4()
    source.GetIJKToRASMatrix(grid)
    grid = matrix_array(grid)[:3, :3]
    view = matrix_array(widget.mrmlSliceNode().GetXYToRAS())
    shape = source.GetImageData().GetDimensions()[::-1]

    def strokes(lines):
        mask = np.zeros(shape, dtype=bool)
        for line in lines:
            pts = [voxel_point(widget, source, view_xy(p, status["width"], status["height"]))[0]
                   for p in line]
            for start, end in zip(pts, pts[1:] or pts):
                brush(mask, start, end, grid, view, radius, True)
        require(mask.any(), "A seed missed all voxels. Use a larger radius.")
        return mask

    fg, bg = strokes(params["foreground"]), strokes(params["background"])
    require(not np.any(fg & bg), "Target and background seeds overlap. Separate them.")
    return fg, bg, params


def preview_seeds(widget, source, status, request, previous=None):
    """Initialize native growth from the full set of original and supplemental marks."""
    import numpy as np
    import vtk

    fg, bg, params = seed_masks(widget, source, status, request, previous)
    locality = params["locality"]
    plane = None
    if params["scope"] == "slice":
        view = matrix_array(widget.mrmlSliceNode().GetXYToRAS())
        matrix = vtk.vtkMatrix4x4()
        source.GetIJKToRASMatrix(matrix)
        grid = matrix_array(matrix)[:3, :3]
        normal = np.cross(view[:3, 0], view[:3, 1]) @ grid
        axis = int(np.argmax(np.abs(normal)))
        require(np.linalg.norm(np.delete(normal, axis)) < abs(normal[axis]) * 1e-5,
                "Align the view to a source slice before single-layer growth")
        plane = 2 - axis
        layers = np.flatnonzero((fg | bg).any(axis=tuple(i for i in range(3) if i != plane)))
        require(len(layers) == 1, "Seeds must be on one source layer")
    result = _native_preview(source, fg, bg, locality)
    if plane is not None:
        keep = np.zeros(fg.shape[plane], dtype=bool)
        keep[layers[0]] = True
        result.swapaxes(0, plane)[~keep] = False
    require(result.sum() > fg.sum(), "No growth beyond seeds. Review the strokes.")
    png = _overlay(widget, source, result)
    stats = dict(effect="Grow from seeds", scope=params["scope"], locality=locality,
                 foreground_voxels=int(fg.sum()), background_voxels=int(bg.sum()),
                 candidate_voxels=int(result.sum()), committed=False)
    return dict(mask=np.packbits(result), params=params, png=png, stats=stats)
