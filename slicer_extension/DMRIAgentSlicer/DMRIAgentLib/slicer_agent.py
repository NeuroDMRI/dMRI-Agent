"""Slicer display helpers and frame-bound draft edits for Slicer Python requests."""

from contextlib import contextmanager
from contextvars import ContextVar
import json

from .tract_selection import (
    select_fibers as select_fibers,
    tractography_capabilities as tractography_capabilities,
)

_active = ContextVar("slicer_agent_computer", default=None)


@contextmanager
def bind(computer):
    token = _active.set(computer)
    try:
        yield
    finally:
        _active.reset(token)


def segment_editor(frame):
    """Start a batch against a single observed slice frame. Call apply() once."""
    if _active.get() is None:
        raise RuntimeError("Enable Computer Use with code for this request")
    return _Draft(frame)


def _display_source(volume, mrml_class):
    import slicer

    if _active.get() is None:
        raise RuntimeError("A live SlicerAgent session with visual tools is required")
    if isinstance(volume, str):
        volume = slicer.mrmlScene.GetNodeByID(volume)
    if (
        not volume
        or not volume.IsA(mrml_class)
        or volume.GetScene() != slicer.mrmlScene
        or not volume.GetImageData()
    ):
        raise ValueError(f"Expected a loaded {mrml_class} or its MRML ID")
    return volume


def show_volume(volume, preset, *, cut_front=None):
    """Render a scalar volume. Optional cut_front removes a fraction of its RAS +A extent from display."""
    import slicer

    volume = _display_source(volume, "vtkMRMLScalarVolumeNode")
    manager = slicer.app.layoutManager()
    widget = manager.threeDWidget(0) if manager.threeDViewCount else None
    if not widget or not widget.threeDView().isVisible():
        raise ValueError("Make a 3D view visible before rendering")
    logic = slicer.modules.volumerendering.logic()
    template = logic.GetPresetByName(preset)
    if not template:
        raise ValueError("Unknown volume rendering preset")
    if cut_front is not None:
        if (
            type(cut_front) not in (float, int)
            or not 0 < cut_front < 1
            or volume.GetParentTransformNode()
        ):
            raise ValueError(
                "Use a fraction strictly between 0 and 1 on an untransformed volume"
            )
        bounds = [0.0] * 6
        volume.GetRASBounds(bounds)
        bounds[3] -= cut_front * (bounds[3] - bounds[2])
        sizes = [hi - lo for lo, hi in zip(bounds[::2], bounds[1::2])]
        if not all(size > 0 for size in sizes):
            raise ValueError("Invalid source volume extent")
    display = logic.GetFirstVolumeRenderingDisplayNode(volume)
    if display and display.GetAttribute("SlicerAgent.Rendering") != "1":
        raise ValueError(
            "An existing rendering is in use. Inspect its settings before editing."
        )
    if display is None:
        display = logic.CreateDefaultVolumeRenderingNodes(volume)
        if display:
            display.SetAttribute("SlicerAgent.Rendering", "1")
    if (
        not display
        or display.GetVolumeNodeID() != volume.GetID()
        or not display.GetVolumePropertyNode()
    ):
        raise RuntimeError("Missing rendering display or property")
    if not display.IsDisplayableInView(widget.mrmlViewNode().GetID()):
        raise ValueError("Rendering is excluded from this 3D view")
    display.SetFollowVolumeDisplayNode(False)
    display.GetVolumePropertyNode().Copy(template)
    if cut_front is not None:
        roi = display.GetMarkupsROINode()
        if not roi or roi.GetAttribute("SlicerAgent.Crop") != display.GetID():
            roi = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLMarkupsROINode", "Display crop"
            )
            roi.SetAttribute("SlicerAgent.Crop", display.GetID())
            roi.CreateDefaultDisplayNodes()
        roi.SetCenter(*[(lo + hi) / 2 for lo, hi in zip(bounds[::2], bounds[1::2])])
        roi.SetSize(*sizes)
        roi.SetInsideOut(True)
        roi.SetDisplayVisibility(False)
        display.SetAndObserveROINodeID(roi.GetID())
        display.SetCroppingEnabled(True)
    display.SetVisibility3D(True)
    display.SetVisibility(True)
    view = widget.threeDView()
    view.resetFocalPoint()
    view.forceRender()
    roi = display.GetMarkupsROINode()
    cropped = bool(roi and display.GetCroppingEnabled())
    if cut_front is not None and not cropped:
        raise RuntimeError("Requested rendering crop did not take effect")
    return dict(
        volume_id=volume.GetID(),
        display_id=display.GetID(),
        preset=preset,
        visible=bool(display.GetVisibility() and display.GetVisibility3D()),
        cropped=cropped,
        roi_id=roi.GetID() if cropped else None,
        roi_center_ras=list(roi.GetCenter()) if cropped else None,
        roi_size_mm=list(roi.GetSize()) if cropped else None,
    )


def show_tensor_glyphs(tensor, view="Red", *, scale=150.0, geometry="Lines"):
    """Use Volumes to show major-eigenvector glyphs and check the visible slice geometry."""
    import slicer

    tensor = _display_source(tensor, "vtkMRMLDiffusionTensorVolumeNode")
    if not tensor.GetImageData().GetPointData().GetTensors():
        raise ValueError("The input volume contains no tensors")
    widget = slicer.app.layoutManager().sliceWidget(view)
    if not widget or not widget.sliceView().isVisible():
        raise ValueError("Choose a visible slice")
    if geometry not in ("Lines", "Ellipsoids", "Tubes") or not 0 < scale <= 1000:
        raise ValueError("Invalid glyph geometry or scale")
    tensor.CreateDefaultDisplayNodes()
    display = tensor.GetDisplayNode()
    display.SetAndObserveColorNodeID("vtkMRMLColorTableNodeGrey")
    display.SetScalarInvariantToFractionalAnisotropy()
    display.AddSliceGlyphDisplayNodes(tensor)
    slicer.util.setSliceViewerLayers(
        background=tensor, foreground=None, label=None, fit=True
    )
    slicer.util.selectModule("Volumes")
    slicer.modules.volumes.widgetRepresentation().setEditedNode(tensor, "", "")
    target = None
    for index in range(tensor.GetNumberOfDisplayNodes()):
        glyph = tensor.GetNthDisplayNode(index)
        if not glyph.IsA("vtkMRMLDiffusionTensorVolumeSliceDisplayNode"):
            continue
        enabled = glyph.GetName() == view
        if enabled:
            prop = glyph.GetDiffusionTensorDisplayPropertiesNode()
            prop.SetGlyphEigenvectorToMajor()
            getattr(prop, "SetGlyphGeometryTo" + geometry)()
            prop.SetColorGlyphBy(prop.ColorOrientation)
            prop.SetGlyphScaleFactor(scale)
            glyph.SetColorModeToScalar()
            glyph.SetAndObserveColorNodeID("vtkMRMLColorTableNodeFullRainbow")
            glyph.SetOpacity(0.9)
            target = glyph
        glyph.SetVisibility(enabled)
        glyph.SetVisibility2D(enabled)
    slicer.app.processEvents()
    widget.sliceView().forceRender()
    data = target.GetSliceOutputPolyData() if target else None
    cells = data.GetNumberOfCells() if data else 0
    if not cells or not target.GetVisibility() or not target.GetVisibility2D():
        raise RuntimeError(
            "No visible glyphs on this slice. Check tensor coverage and the current slice."
        )
    return dict(
        tensor_id=tensor.GetID(),
        view=view,
        displayed_cells=cells,
        glyph_id=target.GetID(),
        geometry=prop.GetGlyphGeometryAsString(prop.GetGlyphGeometry()),
        eigenvector=prop.GetGlyphEigenvectorAsString(prop.GetGlyphEigenvector()),
        scale=prop.GetGlyphScaleFactor(),
    )


class _Draft:
    def __init__(self, frame):
        self.frame = frame
        self.steps = []

    def _add(self, action, **params):
        self.steps.append(dict(action=action, **params))
        return self

    def threshold(self, low, high):
        return self._add("threshold", low=low, high=high)

    def keep_selected_island(self, x, y):
        return self._add("keep_component", start=[x, y])

    def polygon(self, points, erase=False):
        return self._add("erase_polygon" if erase else "polygon", points=points)

    def paint(self, start, radius_mm, end=None, erase=False):
        return self._add(
            "erase" if erase else "paint", start=start, end=end, radius_mm=radius_mm
        )

    def show_3d(self, opacity=1.0):
        return self._add("surface", opacity=opacity)

    def apply(self):
        """Commit once. The receipt includes readback and per-step voxel counts."""
        computer = _active.get()
        if computer is None:
            raise RuntimeError("No active hybrid request")
        request = dict(frame=self.frame, action="batch", steps=self.steps)
        result = computer.handle(
            json.dumps(request, allow_nan=False, separators=(",", ":")).encode()
        )
        if not result["ok"]:
            raise ValueError(result["error"])
        return result
