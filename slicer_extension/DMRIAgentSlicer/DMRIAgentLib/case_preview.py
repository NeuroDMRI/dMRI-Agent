"""Small local identification previews, independent of all active Slicer views."""

from __future__ import annotations

from io import BytesIO


def preview(node):
    """Return a PNG or None. Missing optional image libraries must never prevent saving."""
    try:
        return _render(node)
    except Exception:
        return None


def _render(node):
    import numpy as np
    import slicer
    from PIL import Image, ImageDraw

    size = (240, 152)
    if node.IsA("vtkMRMLVolumeNode") and node.GetImageData():
        a = slicer.util.arrayFromVolume(node)
        a = a[len(a) // 2]
        if a.ndim > 2:
            a = a[..., 0]
        a = a[:: -max(1, len(a) // 400), :: max(1, a.shape[1] // 500)].astype(np.float32)
        lo, hi = np.nanpercentile(a, [1, 99])
        image = Image.fromarray(np.clip((a - lo) * (255 / max(hi - lo, 1e-6)), 0, 255).astype(np.uint8))
    elif node.IsA("vtkMRMLSegmentationNode"):
        obj = node.GetSegmentation()
        if not obj.GetNumberOfSegments():
            return None
        # Sample existing labelmaps only. Do not create a new representation or voxelize a mesh.
        from vtk.util.numpy_support import vtk_to_numpy
        from slicer import vtkSegmentationConverter

        name = vtkSegmentationConverter.GetSegmentationBinaryLabelmapRepresentationName()
        images = []
        for i in range(min(4, obj.GetNumberOfSegments())):
            seg = obj.GetNthSegment(i)
            data = seg.GetRepresentation(name)
            if not data or not data.GetPointData().GetScalars():
                continue
            a = vtk_to_numpy(data.GetPointData().GetScalars()).reshape(data.GetDimensions()[::-1])
            projection = (
                a[:: max(1, a.shape[0] // 128), :: -max(1, a.shape[1] // 180), :: max(1, a.shape[2] // 200)]
                == seg.GetLabelValue()
            ).any(axis=0)
            color = np.array(seg.GetColor()) * 255
            tile = Image.fromarray((projection[..., None] * color).astype(np.uint8))
            if tile.getbbox():
                images.append(tile.crop(tile.getbbox()))
        if not images:
            return None
        image = Image.new("RGB", size, "#0f172a")
        width = size[0] // len(images)
        for i, piece in enumerate(images):
            scale = min((width - 6) / piece.width, (size[1] - 8) / piece.height)
            piece = piece.resize((max(1, round(piece.width * scale)), max(1, round(piece.height * scale))))
            image.paste(piece, (i * width + (width - piece.width) // 2, (size[1] - piece.height) // 2))
    elif node.IsA("vtkMRMLModelNode") or node.IsA("vtkMRMLMarkupsNode"):
        from vtk.util.numpy_support import vtk_to_numpy

        marks = node.IsA("vtkMRMLMarkupsNode")
        if marks:
            points = slicer.util.arrayFromMarkupsControlPoints(node)
        else:
            points = vtk_to_numpy(node.GetMesh().GetPoints().GetData())
        points = points[:: max(1, len(points) // 35000)]
        xy = points @ np.array([[1, 0], [0.35, 0.32], [0, -1]])
        xy -= xy.min(axis=0)
        xy *= min((np.array(size) - 15) / np.maximum(xy.max(axis=0), 0.0001))
        xy += (np.array(size) - xy.max(axis=0)) / 2
        image = Image.new("RGB", size, "#0f172a")
        draw = ImageDraw.Draw(image)
        if marks:
            for x, y in xy:
                draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#7dd3fc")
        else:
            draw.point(xy.flatten().tolist(), fill="#b2cce7")
    else:
        return None
    scale = min(size[0] / image.width, size[1] / image.height)
    image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
