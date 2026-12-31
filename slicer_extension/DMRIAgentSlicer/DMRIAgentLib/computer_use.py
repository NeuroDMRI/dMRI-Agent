"""Session-scoped Slicer Computer Use provider. Runs only on Slicer's GUI thread.

No generated code, global input, device access, or filesystem paths. The only
editable data are draft segments created by this provider on a reference grid.
"""

from __future__ import annotations

import base64
from collections import deque
import hashlib
import json
import secrets


class Refused(ValueError):
    """A public, non-identifying explanation of a failed precondition."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def number(value, low, high):
    require(
        type(value) in (int, float) and low <= value <= high,
        f"Expected a finite number between {low} and {high}",
    )
    return float(value)


def view_xy(point, width, height):
    """DSH-style 0..999 relative input, top left to VTK bottom left."""
    require(
        isinstance(point, list)
        and len(point) == 2
        and all(type(v) is int and 0 <= v < 1000 for v in point),
        "Expected [x,y] integers in 0..999 from the top left",
    )
    return point[0] * width // 1000, height - 1 - point[1] * height // 1000


def capture(view):
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy

    window = view.renderWindow()
    width, height = window.GetSize()
    require(min(width, height) > 1 and width * height <= 16_000_000, "Invalid or oversized viewport")
    grab = vtk.vtkWindowToImageFilter()
    grab.SetInput(window)
    grab.SetInputBufferTypeToRGB()
    # Omit text actors (especially patient/series names) from model pixels.
    # Burned-in identifiers still require de-identification before loading.
    labels = []
    renderers = window.GetRenderers()
    for index in range(renderers.GetNumberOfItems()):
        props = renderers.GetItemAsObject(index).GetViewProps()
        for p in range(props.GetNumberOfItems()):
            actor = props.GetItemAsObject(p)
            if actor.GetVisibility() and any(
                actor.IsA(t)
                for t in (
                    "vtkCornerAnnotation",
                    "vtkTextActor",
                    "vtkTextActor3D",
                    "vtkBillboardTextActor3D",
                )
            ):
                labels.append(actor)
    try:
        for actor in labels:
            actor.VisibilityOff()
        view.forceRender()
        grab.Update()
    finally:
        for actor in labels:
            actor.VisibilityOn()
        if labels:
            view.scheduleRender()
    image = grab.GetOutput()
    require(image.GetDimensions()[:2] == (width, height), "Viewport size changed")
    writer = vtk.vtkPNGWriter()
    writer.SetWriteToMemory(True)
    writer.SetInputData(image)
    writer.Write()
    png = vtk_to_numpy(writer.GetResult()).tobytes()
    require(0 < len(png) <= 12 * 1024**2, "Capture too large. Use a smaller view.")
    return png, width, height


def matrix_array(matrix):
    import numpy as np

    return np.array([[matrix.GetElement(i, j) for j in range(4)] for i in range(4)])


def voxel_point(widget, source, xy):
    """World RAS and continuous IJK for a slice pixel. Only untransformed grids."""
    import vtk
    import numpy as np

    require(not source.GetParentTransformNode(), "Editing transformed volumes is not supported")
    node = widget.mrmlSliceNode()
    require(node.GetLayoutGridRows() == node.GetLayoutGridColumns() == 1, "Lightbox views are unsupported")
    ras = node.GetXYToRAS().MultiplyPoint((*xy, 0, 1))
    matrix = vtk.vtkMatrix4x4()
    source.GetRASToIJKMatrix(matrix)
    ijk = np.array(matrix.MultiplyPoint(ras)[:3])
    shape = np.array(source.GetImageData().GetDimensions())
    require(np.all(ijk >= -0.5) and np.all(ijk < shape - 0.5), "Point outside the source image")
    return ijk, list(ras[:3])


def source_bounds(widget, source, width, height):
    """Exact valid normalized XY intervals for axis-aligned, untransformed slices."""
    import numpy as np
    import vtk

    node = widget.mrmlSliceNode()
    if (source.GetParentTransformNode() or node.GetLayoutGridRows() != 1
            or node.GetLayoutGridColumns() != 1 or source.GetImageData().GetExtent()[::2] != (0, 0, 0)):
        return None
    matrix = vtk.vtkMatrix4x4()
    source.GetRASToIJKMatrix(matrix)
    mapping = (matrix_array(matrix) @ matrix_array(node.GetXYToRAS()))[:3]
    axes = np.abs(mapping[:, :2]) > 1e-8
    if not (np.all(axes.sum(axis=0) == 1) and np.all(axes.sum(axis=1) <= 1)):
        return None
    sizes = np.array(source.GetImageData().GetDimensions())
    if np.any((~axes.any(axis=1)) & ((mapping[:, 3] < -0.5) | (mapping[:, 3] >= sizes - 0.5))):
        return None
    bounds = []
    for axis, pixels in enumerate((width, height)):
        row = int(axes[:, axis].argmax())
        xy = np.arange(1000) * pixels // 1000
        if axis:
            xy = pixels - 1 - xy
        coordinate = mapping[row, axis] * xy + mapping[row, 3]
        valid = np.flatnonzero((coordinate >= -0.5) & (coordinate < sizes[row] - 0.5))
        if not len(valid):
            return None
        bounds.append([int(valid[0]), int(valid[-1])])
    return [[bounds[0][i], bounds[1][i]] for i in (0, 1)]


def brush(mask, start, end, grid, view_to_ras, radius, add):
    """Rasterize a round stroke on a single slice, including oblique views.

    Use the nearest voxel center per column along the dominant through-plane
    axis. The half-open slab assigns boundary ties to one voxel only.
    """
    import numpy as np

    normal = np.cross(view_to_ras[:3, 0], view_to_ras[:3, 1])
    require(np.linalg.norm(normal) > 0, "Degenerate slice plane")
    normal /= np.linalg.norm(normal)
    thickness = np.max(np.abs(normal @ grid))
    require(thickness > 0, "Invalid reference geometry")
    pad = np.linalg.norm(np.linalg.inv(grid), axis=1) * (radius + thickness / 2)
    volume = mask.transpose(2, 1, 0)
    lower = np.maximum(0, np.floor(np.minimum(start, end) - pad)).astype(int)
    upper = np.minimum(volume.shape, np.ceil(np.maximum(start, end) + pad) + 1).astype(int)
    region = tuple(slice(lo, hi) for lo, hi in zip(lower, upper))
    require(volume[region].size <= 4_000_000, "Use a smaller or shorter brush stroke")
    i, j, k = np.ogrid[region]
    delta = (i - start[0], j - start[1], k - start[2])
    xyz = [sum(c * d for c, d in zip(row, delta)) for row in grid]
    depth = sum(c * d for c, d in zip(normal, xyz))
    direction = grid @ (end - start)
    t = np.clip(sum(c * d for c, d in zip(direction, xyz)) / max(direction @ direction, 1e-12), 0, 1)
    dist_sq = sum((x - n * depth - c * t) ** 2 for x, n, c in zip(xyz, normal, direction))
    footprint = (depth >= -thickness / 2) & (depth < thickness / 2) & (dist_sq <= radius**2)
    volume[region][footprint] = add


def polygon(mask, vertices, add):
    """Fill a simple ring of continuous IJK points, one voxel per through-plane column."""
    import numpy as np

    points = np.asarray(vertices, dtype=float)
    require(3 <= len(points) <= 96 and points.shape == (len(points), 3), "Expected 3..96 vertices")
    if np.array_equal(points[0], points[-1]):
        points = points[:-1]
    require(len(points) >= 3 and len(np.unique(points, axis=0)) == len(points),
            "Polygon needs distinct vertices")
    # Choose a well-conditioned projection even for oblique, anisotropic volumes.
    delta = points - points[0]
    normals = np.cross(delta, np.roll(delta, -1, axis=0))
    normal = normals[np.linalg.norm(normals, axis=1).argmax()]
    depth = int(np.argmax(abs(normal)))
    require(abs(normal[depth]) > 1e-8, "Degenerate polygon")
    a, b = (axis for axis in range(3) if axis != depth)
    ring = points[:, [a, b]]
    edges = list(zip(ring, np.roll(ring, -1, axis=0)))

    def side(p, q, r):
        cross = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(cross) < 1e-8 else (1 if cross > 0 else -1)

    for i, (p, q) in enumerate(edges):
        prev = ring[i - 1]
        require(side(prev, p, q) or (p - prev) @ (q - p) > 0, "Polygon doubles back")
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            r, s = edges[j]
            if (np.any(np.maximum(p, q) < np.minimum(r, s) - 1e-8)
                    or np.any(np.maximum(r, s) < np.minimum(p, q) - 1e-8)):
                continue
            require(side(p, q, r) * side(p, q, s) > 0 or side(r, s, p) * side(r, s, q) > 0,
                    "Self-intersecting polygon. Supply the boundary in order.")

    x0, y0 = np.ceil(ring.min(axis=0)).astype(int)
    x1, y1 = np.floor(ring.max(axis=0)).astype(int) + 1
    require(0 < (x1 - x0) * (y1 - y0) <= 4_000_000, "Invalid polygon footprint")
    x, y = np.ogrid[x0:x1, y0:y1]
    inside = np.zeros((x1 - x0, y1 - y0), dtype=bool)
    for (px, py), (qx, qy) in edges:
        if py != qy:
            inside ^= ((py > y) != (qy > y)) & (x < px + (y - py) * (qx - px) / (qy - py))
    row, col = np.nonzero(inside)
    require(row.size, "Polygon contains no voxel centers")
    ijk = [None] * 3
    ijk[a], ijk[b] = row + x0, col + y0
    origin = points[0]
    z = origin[depth] - (normal[a] * (ijk[a] - origin[a]) + normal[b] * (ijk[b] - origin[b])) / normal[depth]
    ijk[depth] = np.floor(z + 0.5).astype(int)
    require(all(axis.min() >= 0 and axis.max() < n for axis, n in zip(ijk, mask.shape[::-1])),
            "Polygon outside the source image")
    mask[tuple(ijk[::-1])] = add
    return int(row.size)


class SlicerComputer:
    MAX_VOXELS = 128 * 1024**2

    def __init__(self):
        from .ct_reconstruction import CTDrafts
        self.ct = CTDrafts()
        self.frame = None
        self.growth = None
        self.draft = self.source = self.segment = None
        self.version = None
        self.voxels = 0
        self.checkpoints = deque(maxlen=4)
        self.busy = False

    def handle(self, body):
        if self.busy:
            return {"ok": False, "error": "Busy. Observe again when rendering finishes."}
        self.busy = True
        try:
            require(len(body) <= 4096, "Request too large")
            request = json.loads(body)
            require(isinstance(request, dict), "Expected an object")
            return {"ok": True, **self._run(request)}
        except Refused as exc:
            return {"ok": False, "error": str(exc)}
        except (ValueError, TypeError, KeyError, OverflowError):
            return {"ok": False, "error": "Invalid parameters. Observe again."}
        except Exception:
            # Do not return local paths, image names or tracebacks to a model.
            return {"ok": False, "error": "Slicer operation failed. Inspect state before continuing."}
        finally:
            self.busy = False

    def _state(self, name):
        import slicer

        manager = slicer.app.layoutManager()
        require(name in ("Red", "Green", "Yellow", "3D"), "Unknown viewport")
        if name == "3D":
            w = manager.threeDWidget(0) if manager.threeDViewCount else None
            view = w.threeDView() if w else None
            source = None
        else:
            w = manager.sliceWidget(name)
            view = w.sliceView() if w else None
            source = w.sliceLogic().GetBackgroundLayer().GetVolumeNode() if w else None
            require(
                source is not None
                and source.GetClassName() in (
                    "vtkMRMLScalarVolumeNode",
                    "vtkMRMLDiffusionWeightedVolumeNode",
                    "vtkMRMLDiffusionTensorVolumeNode",
                )
                and source.GetImageData() is not None,
                "Choose a scalar, DWI or tensor background volume in this view",
            )
        require(view is not None and view.isVisible(), "Viewport hidden. Choose a visible view.")
        if self.draft and not self.draft.GetScene():
            self.draft = self.segment = self.source = self.version = None
            self.checkpoints.clear()
        png, width, height = capture(view)
        status = dict(
            view=name,
            width=width,
            height=height,
            layout=manager.layout,
            draft=bool(self.draft),
            undo_steps=len(self.checkpoints),
        )
        binding = [manager.layout, width, height, hashlib.sha256(png).digest()]
        if self.ct.source is not None:
            status["ct"] = self.ct.state()
            status["undo_steps"] += len(self.ct.nodes)
            binding.append(self.ct.binding())
        if source:
            data = source.GetImageData()
            node = w.mrmlSliceNode()
            status.update(
                orientation=node.GetOrientationString(),
                offset_mm=w.sliceLogic().GetSliceOffset(),
                spacing_mm=source.GetSpacing(),
                background_type=source.GetClassName(),
                view_only=source.GetClassName() != "vtkMRMLScalarVolumeNode",
                dimensions=data.GetDimensions(),
                transformed=bool(source.GetParentTransformNode()),
                bound_to_draft=self.source == source,
            )
            display = source.GetDisplayNode()
            bounds = source_bounds(w, source, width, height)
            if bounds is not None:
                status["source_bounds_xy"] = bounds
            composite = w.sliceLogic().GetSliceCompositeNode()
            if not status["view_only"]:
                status["intensity_range"] = data.GetScalarRange()
                if display:
                    status.update(window=display.GetWindow(), level=display.GetLevel())
            status["foreground_overlay"] = bool(
                composite.GetForegroundVolumeID() and composite.GetForegroundOpacity() > 0
            )
            binding.extend(
                (node.GetID(), matrix_array(node.GetXYToRAS()).tolist(), self._source_stamp(source))
            )
        else:
            binding.append(
                view.renderWindow().GetRenderers().GetFirstRenderer().GetActiveCamera().GetMTime()
            )
        if self.draft:
            status["draft_modified_externally"] = not self._owned()
            if not status["draft_modified_externally"]:
                status["draft_voxels"] = self.voxels
            display = self.draft.GetDisplayNode()
            status["surface_visible"] = bool(
                self.voxels
                and display.GetVisibility()
                and display.GetVisibility3D()
                and display.GetSegmentVisibility(self.segment)
            )
            binding.extend(
                (self.draft.GetID(), self.draft.GetMTime(), self.draft.GetDisplayNode().GetMTime())
            )
        return w, source, png, status, binding

    @staticmethod
    def _source_stamp(source):
        return (
            source.GetID(),
            source.GetMTime(),
            source.GetImageData().GetMTime(),
            source.GetTransformNodeID(),
            source.GetDisplayNode().GetMTime() if source.GetDisplayNode() else None,
        )

    def _version(self):
        import vtk

        m = vtk.vtkMatrix4x4()
        self.source.GetIJKToRASMatrix(m)
        seg = self.draft.GetSegmentation()
        segment = seg.GetSegment(self.segment)
        if not segment or seg.GetNumberOfSegments() != 1 or self.draft.GetParentTransformNode():
            return None
        rep = segment.GetRepresentation("Binary labelmap")
        # A manual undo can replace the representation object with an older one.
        return (
            self.source.GetImageData().GetMTime(),
            matrix_array(m).tolist(),
            rep.GetAddressAsString("") if rep else None,
            rep.GetMTime() if rep else None,
        )

    def _owned(self):
        return bool(
            self.draft
            and self.draft.GetScene()
            and self.source
            and self.source.GetScene()
            and self.source.GetImageData()
            and not self.source.GetParentTransformNode()
            and self.version is not None
            and self._version() == self.version
        )

    def target_preview(self, args):
        """Show the proposed seed/stroke locally. Revalidate again at execution time."""
        import qt

        require(self.frame and args.get("frame") == self.frame[0], "Expired target")
        _, name, expected = self.frame
        _, _, png, state, binding = self._state(name)
        require(not state.get("view_only"), "Drawing requires a scalar background")
        require(name != "3D" and binding == expected, "View changed")
        show_candidate = args.get("stage") == "apply" or (
            args.get("stage") == "refine" and not args.get("foreground") and not args.get("background")
        )
        if show_candidate:
            require(self.growth, "No seed preview")
            png = self.growth["png"]
        image = qt.QPixmap()
        require(image.loadFromData(qt.QByteArray(png), "PNG"), "Preview unavailable")
        image = image.scaled(235, 128, qt.Qt.KeepAspectRatio, qt.Qt.SmoothTransformation)
        if show_candidate:
            return name, image

        def marker(point):
            x, y = view_xy(point, state["width"], state["height"])
            return qt.QPoint(
                round((x + 0.5) * image.width() / state["width"]),
                round((state["height"] - y - 0.5) * image.height() / state["height"]),
            )

        paths = []
        steps = args.get("steps", [args])
        require(isinstance(steps, list) and 1 <= len(steps) <= 12, "Invalid preview")
        for edit in steps:
            if edit.get("stage") in ("preview", "refine"):
                for key in ("foreground", "background"):
                    for stroke in edit.get(key) or []:
                        line = [marker(p) for p in stroke]
                        paths.append((line, key))
            elif edit["action"] in ("polygon", "erase_polygon"):
                require(isinstance(edit["points"], list) and 3 <= len(edit["points"]) <= 96,
                        "Expected 3..96 vertices")
                path = [marker(p) for p in edit["points"]]
                paths.append((path + path[:1], True))
            elif edit.get("start"):
                paths.append(([marker(edit["start"]), marker(edit.get("end") or edit["start"])], False))
        require(paths, "No target")
        painter = qt.QPainter(image)
        try:
            painter.setRenderHint(qt.QPainter.Antialiasing)
            for color, width in (("#111827", 4), ("#ffbe42", 2)):
                painter.setPen(qt.QPen(qt.QColor(color), width))
                for path, closed in paths:
                    if closed in ("foreground", "background"):
                        ink = "#26f5b5" if closed == "foreground" else "#ff526b"
                        painter.setPen(qt.QPen(qt.QColor(ink if width == 2 else color), width))
                        if len(path) == 1:
                            painter.drawEllipse(path[0], 3, 3)
                    for start, end in zip(path, path[1:]):
                        painter.drawLine(start, end)
                    if not closed:
                        for point in path:
                            painter.drawEllipse(point, 6, 6)
        finally:
            painter.end()
        return name, image

    def _sample(self, widget, source, status, points):
        """Measure the background at approved viewport coordinates, never overlay colors."""
        import numpy as np
        import slicer

        require(isinstance(points, list) and 1 <= len(points) <= 8, "Choose 1 to 8 sample points")
        data = source.GetImageData()
        require(
            data.GetExtent()[::2] == (0, 0, 0) and data.GetNumberOfScalarComponents() == 1,
            "Sampling requires a zero-based scalar grid",
        )
        array = slicer.util.arrayFromVolume(source)
        samples = []
        for point in points:
            xy = view_xy(point, status["width"], status["height"])
            ijk, _ = voxel_point(widget, source, xy)
            kji = tuple(np.floor(ijk[::-1] + 0.5).astype(int))
            patch = array[tuple(slice(max(0, n - 2), n + 3) for n in kji)]
            require(np.isfinite(patch).all(), "Non-finite sample")
            samples.append(
                dict(
                    point=point, raw=float(array[kji]), range_5x5x5=[float(patch.min()), float(patch.max())]
                )
            )
        return samples

    def _run(self, request):
        import slicer

        action = request["action"]
        old, self.frame = self.frame, None  # a fresh observation supersedes the previous capability
        growth, self.growth = self.growth, None
        if action == "observe":
            name = request["view"]
            w, source, png, status, binding = self._state(name)
            if request.get("points") is not None:
                require(not status.get("view_only"), "Sampling requires a scalar background")
                require(
                    source and old and (request.get("frame"), name, binding) == old,
                    "STALE_FRAME: observe this slice again before sampling",
                )
                status["samples"] = self._sample(w, source, status, request["points"])
            frame = secrets.token_hex(6)
            self.frame = (frame, name, binding)
            return dict(frame=frame, **status, png=base64.b64encode(png).decode("ascii"))
        require(old and request.get("frame") == old[0], "STALE_FRAME: observe again before acting")
        _, name, expected = old
        w, source, _, status, binding = self._state(name)
        require(binding == expected, "VIEW_CHANGED: observe again before acting")
        if status.get("view_only"):
            require(action in {"scroll", "zoom", "layout"}, "Diffusion views support navigation only")
        if action == "module":
            require(not self.draft and source and not status["foreground_overlay"],
                    "Observe a CT slice without a foreground overlay or another draft")
            return self.ct.run(source, request["module"], request.get("target"))
        if action == "layout":
            layouts = {
                "four": slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView,
                "axial": slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView,
                "3d": slicer.vtkMRMLLayoutNode.SlicerLayoutOneUp3DView,
            }
            manager = slicer.app.layoutManager()
            manager.setLayout(layouts[request["layout"]])
            return {"layout": manager.layout}
        if action == "orbit":
            require(name == "3D", "Observe 3D first")
            camera = w.threeDView().renderWindow().GetRenderers().GetFirstRenderer().GetActiveCamera()
            camera.Azimuth(number(request["degrees"], -180, 180))
            camera.OrthogonalizeViewUp()
            w.threeDView().forceRender()
            return {"camera_position": list(camera.GetPosition())}
        if action == "surface":
            return self._surface(source, request["opacity"])
        require(source is not None, "Use a slice view")
        logic = w.sliceLogic()
        if action == "scroll":
            steps = request["steps"]
            require(type(steps) is int and 0 < abs(steps) <= 128, "Invalid slice step count")
            spacing = logic.GetLowestVolumeSliceSpacing()[2]
            bounds = [0.0] * 6
            logic.GetSliceBounds(bounds)
            offset = logic.GetSliceOffset() + steps * spacing
            require(bounds[4] <= offset <= bounds[5], "Requested slice is outside the volume")
            logic.SetSliceOffset(offset)
            return {"offset_mm": logic.GetSliceOffset(), "applied_steps": steps,
                    "previous_offset_mm": offset - steps * spacing, "step_mm": spacing}
        if action == "zoom":
            factor = number(request["factor"], 0.25, 4.0)
            node = w.mrmlSliceNode()
            x, y, z = node.GetFieldOfView()
            require(0.1 <= x / factor <= 5000, "Zoom outside limits")
            node.SetFieldOfView(x / factor, y / factor, z)
            return {"field_mm": node.GetFieldOfView()}
        if action == "window":
            d = source.GetDisplayNode()
            window = number(request["window"], 0.001, 1e9)
            level = number(request["level"], -1e9, 1e9)
            d.AutoWindowLevelOff()
            d.SetWindowLevel(window, level)
            return {"window": d.GetWindow(), "level": d.GetLevel()}
        if action == "undo":
            require((self.ct.source if self.ct.nodes else self.source) == source, "Observe the original background volume")
            return self.undo()
        require(self.ct.source is None, "Use SegmentEditor for CT targets. Start a new session for freehand edits.")
        if action == "grow":
            result = self._grow(w, source, status, request, growth, binding)
        else:
            result = self._edit(w, source, status, request)
        if (action == "batch" and request.get("preview")) or result.get("committed"):
            try:
                result.update(self._run({"action": "observe", "view": name}))
            except Exception:
                result["preview_error"] = "Draft committed. Observe again to review, do not replay."
        return result

    def _surface(self, source, opacity):
        require(
            self.draft and self._owned() and (source is None or self.source == source),
            "No unchanged, matching draft",
        )
        opacity = number(opacity, 0, 1)
        if opacity:
            self.draft.CreateClosedSurfaceRepresentation()
            import vtk

            mesh = vtk.vtkPolyData()
            self.draft.GetClosedSurfaceRepresentation(self.segment, mesh)
            require(mesh.GetNumberOfCells() > 0, "No nonempty surface available")
        display = self.draft.GetDisplayNode()
        display.SetOpacity3D(opacity)
        display.SetVisibility3D(opacity > 0)
        return {"opacity": display.GetOpacity3D(), "visible": bool(display.GetVisibility3D())}

    def _mask(self):
        import slicer

        return slicer.util.arrayFromSegmentBinaryLabelmap(self.draft, self.segment, self.source).astype(
            bool
        )

    def _grow(self, widget, source, status, request, previous, binding):
        import numpy as np
        from .seed_growth import preview_seeds

        stage = request["stage"]
        require(stage in ("preview", "refine", "apply", "discard"), "Unknown seed action")
        require(stage == "preview" or previous, "Initialize Grow from seeds with a fresh preview")
        if stage == "discard":
            return {"discarded": True}
        self._validate_source(source)
        require(not status["foreground_overlay"], "Hide the foreground overlay before drawing seeds")
        if stage == "apply":
            require(not any(request.get(k) is not None for k in ("foreground", "background", "locality",
                    "radius_mm", "scope")), "Apply accepts only a preview frame")
            shape = source.GetImageData().GetDimensions()[::-1]
            candidate = np.unpackbits(previous["mask"], count=int(np.prod(shape))).reshape(shape).astype(bool)
            before = self._mask() if self.draft else np.zeros(shape, dtype=bool)
            return {**previous["stats"], **self._commit(source, before, before | candidate), "committed": True}
        preview = preview_seeds(widget, source, status, request, previous if stage == "refine" else None)
        name = status["view"]
        require(self._state(name)[-1] == binding, "VIEW_CHANGED: observe again before growing")
        frame = secrets.token_hex(6)
        self.frame = (frame, name, binding)
        self.growth = preview
        return dict(**status, **preview["stats"], frame=frame, png=base64.b64encode(preview["png"]).decode("ascii"))

    def _validate_source(self, source):
        data = source.GetImageData()
        require(
            not source.GetParentTransformNode()
            and data.GetExtent()[::2] == (0, 0, 0)
            and data.GetNumberOfScalarComponents() == 1
            and data.GetNumberOfPoints() <= self.MAX_VOXELS,
            "Editing requires an untransformed, zero-based scalar grid of at most 128 Mi voxels",
        )
        require(
            not self.draft or (self.source == source and self._owned()),
            "Source or draft changed. Stop and review manual edits before starting a new session.",
        )

    def _edit(self, widget, source, status, request):
        import slicer
        import numpy as np

        batch = request["action"] == "batch"
        steps = request.get("steps") if batch else [request]
        require(isinstance(steps, list) and 1 <= len(steps) <= 12, "Expected 1..12 edits")
        fields = {
            "threshold": {"low", "high"},
            "paint": {"start", "end", "radius_mm"},
            "erase": {"start", "end", "radius_mm"},
            "keep_component": {"start"},
            "polygon": {"points"},
            "erase_polygon": {"points"},
            "surface": {"opacity"},
        }
        for i, step in enumerate(steps):
            require(isinstance(step, dict) and step.get("action") in fields, "Unsupported edit")
            name = step["action"]
            if batch:
                require(set(step) <= fields[name] | {"action"}, "Unexpected edit parameter")
            if name == "surface":
                require(i == len(steps) - 1 and i > 0, "Surface must follow the last edit")
                number(step["opacity"], 0, 1)
        self._validate_source(source)
        array = slicer.util.arrayFromVolume(source)
        before = self._mask() if self.draft else np.zeros(array.shape, dtype=bool)
        after = before if steps[0]["action"] == "threshold" else before.copy()
        receipts = []
        for step in steps:
            if step["action"] == "surface":
                break
            after, details = self._apply_step(widget, source, status, array, after, step)
            if batch:
                receipts.append(dict(action=step["action"], voxels=int(np.count_nonzero(after)), **details))
        result = {"edits": receipts} if batch else details
        result.update(self._commit(source, before, after))
        if steps[-1]["action"] == "surface":
            try:
                result["surface"] = self._surface(source, steps[-1]["opacity"])
            except Exception:
                result["surface_error"] = "Draft committed, surface unavailable. Review before continuing."
        return result

    def _commit(self, source, before, after):
        import numpy as np
        import slicer

        require(not np.array_equal(before, after), "No change to draft")
        checkpoint = np.packbits(before)
        initial = not self.draft
        if initial:
            self.draft = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLSegmentationNode", "SlicerAgent preview"
            )
            self.source = source
            self.draft.CreateDefaultDisplayNodes()
            self.draft.SetReferenceImageGeometryParameterFromVolumeNode(source)
            self.segment = self.draft.GetSegmentation().AddEmptySegment("", "Draft", (0.05, 0.82, 0.7))
            self.draft.GetDisplayNode().SetVisibility3D(False)
        result = self._write(before, after, initial)
        self.checkpoints.append(checkpoint)
        return result

    @staticmethod
    def _apply_step(widget, source, status, array, after, request):
        import numpy as np
        import vtk

        action = request["action"]
        result = {}
        if action == "threshold":
            low = number(request["low"], -1e12, 1e12)
            high = number(request["high"], low, 1e12)
            after = (array >= low) & (array <= high)
            require(after.any(), "Empty threshold result. Draft unchanged.")
        elif action in ("polygon", "erase_polygon"):
            points = request["points"]
            require(isinstance(points, list) and 3 <= len(points) <= 96, "Expected 3..96 vertices")
            vertices = [voxel_point(widget, source, view_xy(p, status["width"], status["height"]))[0]
                        for p in points]
            result["footprint_voxels"] = polygon(after, vertices, action == "polygon")
        else:
            def pick(key):
                xy = view_xy(request[key], status["width"], status["height"])
                return voxel_point(widget, source, xy)

            start, ras = pick("start")
            result["start_ras_mm"] = ras
            if action == "keep_component":
                import SimpleITK as sitk

                xyz = tuple(np.floor(start + 0.5).astype(int).tolist())
                require(after[xyz[::-1]], "Point must be inside the draft")
                image = sitk.GetImageFromArray(after.astype(np.uint8))
                after = sitk.GetArrayFromImage(sitk.ConnectedThreshold(image, [xyz], 1, 1, 1)).astype(bool)
            else:
                end = pick("end")[0] if request.get("end") is not None else start
                matrix = vtk.vtkMatrix4x4()
                source.GetIJKToRASMatrix(matrix)
                brush(
                    after,
                    start,
                    end,
                    matrix_array(matrix)[:3, :3],
                    matrix_array(widget.mrmlSliceNode().GetXYToRAS()),
                    number(request["radius_mm"], 0.1, 50.0),
                    action == "paint",
                )
        return after, result

    def _write(self, before, after, initial=False):
        import slicer
        import numpy as np

        try:
            slicer.util.updateSegmentBinaryLabelmapFromArray(
                after.astype(np.uint8), self.draft, self.segment, self.source
            )
            actual = self._mask()
            require(np.array_equal(actual, after), "Draft readback failed")
        except Exception:
            if initial:
                slicer.mrmlScene.RemoveNode(self.draft)
                self.draft = self.source = self.segment = self.version = None
            else:
                slicer.util.updateSegmentBinaryLabelmapFromArray(
                    before.astype(np.uint8), self.draft, self.segment, self.source
                )
                require(np.array_equal(self._mask(), before), "Rollback failed. Inspect the draft.")
                self.version = self._version()
            raise
        self.version = self._version()
        self.voxels = int(actual.sum())
        if not self.voxels:
            self.draft.GetDisplayNode().SetVisibility3D(False)
        return {
            "verified": True,
            "draft_voxels": self.voxels,
            "changed_voxels": int(np.count_nonzero(actual ^ before)),
        }

    def undo(self):
        import numpy as np

        self.frame = None
        self.growth = None
        if self.ct.nodes:
            return self.ct.undo()
        require(self.checkpoints and self._owned(), "No unchanged draft edit available to undo")
        before = self._mask()
        previous = np.unpackbits(self.checkpoints[-1], count=before.size).reshape(before.shape).astype(bool)
        receipt = self._write(before, previous)
        self.checkpoints.pop()
        return receipt
