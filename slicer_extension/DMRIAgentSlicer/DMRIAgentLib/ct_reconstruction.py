"""Slicer-native, research-only CT drafts. No DICOM identifiers or paths in receipts."""

from __future__ import annotations

import re
import unicodedata
from .computer_use import require


def is_dual_ct_request(text):
    """Offer the restricted route for short head CT requests. The model still chooses the operations."""
    text = unicodedata.normalize("NFKC", text).casefold()
    # "reconstruct" and "extraction" themselves contain "ct".
    if not re.search(r"(?<![a-z])(?:head)?ct(?:scan)?(?![a-z])|断层扫描|computed tomography", text):
        return False
    return all(
        any(term in text for term in group)
        for group in (
            ("颅骨", "头骨", "skull"),
            ("血肿", "出血", "hematoma", "haematoma", "hemorrhage", "haemorrhage"),
            ("重建", "分割", "三维", "reconstruct", "segment", "3d"),
        )
    )


def find_focus(data, spacing):
    """Look for one prominent compact, persistent high-density region inside the calvarium.

    Conservative software-demo heuristic for axial CT-like raw data. It can miss
    peripheral, small, multifocal or low-contrast targets. Never assigns a diagnosis.
    """
    import numpy as np
    from scipy import ndimage as ndi

    sx, sy, sz = spacing
    pixel_area = sx * sy
    volume = pixel_area * sz
    support = np.zeros(data.shape, dtype=bool)
    core = np.zeros_like(support)
    enclosures = {}
    for k, image in enumerate(data):
        # Enclosed, non-bony cross sections. Exclude air, exterior and thin
        # partial-volume bands next to bone before looking for a seed.
        labels, count = ndi.label(image < 160)
        if not count:
            continue
        areas = np.bincount(labels.ravel())
        for edge in (labels[0], labels[-1], labels[:, 0], labels[:, -1]):
            areas[edge] = 0
        areas[0] = 0
        region = int(areas.argmax())
        if areas[region] * pixel_area < 3600:
            continue
        inside = labels == region
        enclosures[k] = inside
    for k, image in enumerate(data):
        if not enclosures:
            break
        nearest = min(enclosures, key=lambda z: abs(k - z))
        if abs(k - nearest) * sz > 18:
            continue
        inside = enclosures[nearest]
        if k != nearest:
            # Where the bone ring opens near the base, allow continuation
            # within the nearest enclosed footprint, never a new seed there.
            inside = inside & (image < 160) & (image > -100)
        depth = ndi.distance_transform_edt(inside, sampling=(sy, sx))
        values = ndi.gaussian_filter(np.clip(image, -50, 110).astype(np.float32), (0.8 / sy, 0.8 / sx))
        support[k] = (depth >= 3) & (values >= 48) & (values <= 100) & (image >= 44) & (image <= 105)
        if k == nearest:
            core[k] = support[k] & (depth >= 6) & (values >= 58) & (values <= 90)
    labels, _ = ndi.label(support)  # face-connected, like Islands
    sizes = np.bincount(labels.ravel())
    seeds = np.bincount(labels[core], minlength=len(sizes))
    possible = np.flatnonzero((sizes * volume >= 1500) & (seeds * volume >= 600))
    ranked = []
    for label in possible:
        if label == 0:
            continue
        profile = (labels == label).sum(axis=(1, 2))
        if np.count_nonzero(profile * pixel_area >= 45) >= 3 and seeds[label] >= 0.12 * sizes[label]:
            ranked.append((int(seeds[label]), int(label), int(profile.argmax())))
    ranked.sort(reverse=True)
    if not ranked:
        return None, "no_clear_focus"
    if len(ranked) > 1 and ranked[1][0] >= 0.4 * ranked[0][0]:
        return None, "multiple_foci"
    _, label, k = ranked[0]
    mask = labels == label
    # A contiguous high-density candidate can include calcifications or artifacts.
    if mask.sum() * volume > 180_000:
        return None, "ambiguous_extent"
    dist = ndi.distance_transform_edt(mask[k], sampling=(sy, sx))
    j, i = np.unravel_index(dist.argmax(), dist.shape)
    return (mask, [int(i), int(j), k]), "needs_review"


def _source_stamp(source):
    import vtk

    if not source.GetScene() or not source.GetImageData() or source.GetParentTransformNode():
        return None
    m = vtk.vtkMatrix4x4()
    source.GetIJKToRASMatrix(m)
    data = source.GetImageData()
    return (
        source.GetID(),
        data.GetAddressAsString(""),
        data.GetMTime(),
        tuple(m.GetElement(i, j) for i in range(4) for j in range(4)),
    )


def _node_stamp(node, segment_id):
    if not node.GetScene() or node.GetParentTransformNode():
        return None
    segments = node.GetSegmentation()
    segment = segments.GetSegment(segment_id)
    if not segment or segments.GetNumberOfSegments() != 1:
        return None
    representation = segment.GetRepresentation("Binary labelmap")
    if not representation:
        return None
    return (
        node.GetID(),
        segment.GetMTime(),
        representation.GetAddressAsString(""),
        representation.GetMTime(),
    )


def _mask(node, segment_id, source):
    import slicer

    return slicer.util.arrayFromSegmentBinaryLabelmap(node, segment_id, source).astype(bool)


def _editor(source, node, segment_id, target, focus):
    """Use private editor parameters so an existing edit or mask is never repurposed."""
    import numpy as np
    import slicer

    editor = slicer.qMRMLSegmentEditorWidget()
    parameters = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
    try:
        editor.setMRMLScene(slicer.mrmlScene)
        editor.setMRMLSegmentEditorNode(parameters)
        editor.setSegmentationNode(node)
        editor.setSourceVolumeNode(source)
        editor.setCurrentSegmentID(segment_id)
        parameters.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteNone)
        low, high = (350, source.GetImageData().GetScalarRange()[1]) if target == "skull" else (44, 105)
        editor.setActiveEffectByName("Threshold")
        effect = editor.activeEffect()
        require(effect, "Segment Editor Threshold is unavailable")
        effect.setParameter("MinimumThreshold", str(low))
        effect.setParameter("MaximumThreshold", str(high))
        effect.self().onApply()
        initial = _mask(node, segment_id, source)
        data = slicer.util.arrayFromVolume(source)
        require(np.array_equal(initial, (data >= low) & (data <= high)), "Threshold readback mismatch")
        if target == "skull":
            # Exclude couch and thin supports before computing 3D connectivity.
            # A physical opening of the largest head silhouette is applied
            # independently to each acquired slice, never to the bone mask.
            from scipy import ndimage as ndi

            sx, sy, _ = source.GetSpacing()
            filtered = initial.copy()
            for k, image in enumerate(data):
                interior = ndi.distance_transform_edt(image > -200, sampling=(sy, sx)) > 3
                labels, count = ndi.label(interior)
                if count:
                    index = np.bincount(labels.ravel())[1:].argmax() + 1
                    filtered[k] &= ndi.distance_transform_edt(labels != index, sampling=(sy, sx)) <= 3
                else:
                    filtered[k] = False
            require(filtered.any(), "No skull threshold within the head silhouette")
            slicer.util.updateSegmentBinaryLabelmapFromArray(
                filtered.astype(np.uint8), node, segment_id, source
            )
        else:
            # Limit the threshold to the single 6-connected component identified
            # inside the cranial cavity before any surface is generated.
            require(focus is not None and np.all(initial[focus]), "Seed and threshold do not agree")
            slicer.util.updateSegmentBinaryLabelmapFromArray(
                focus.astype(np.uint8), node, segment_id, source
            )
        editor.setActiveEffectByName("Islands")
        islands = editor.activeEffect()
        require(islands, "Segment Editor Islands is unavailable")
        islands.setParameter("Operation", "KEEP_LARGEST_ISLAND")
        islands.setParameter("MinimumSize", "1")
        islands.self().onApply()
        result = _mask(node, segment_id, source)
        require(result.any() and np.all(initial[result]), "Islands readback mismatch")
        if target != "skull":
            require(np.array_equal(result, focus), "Candidate readback mismatch")
        return {"threshold": [low, high], "voxels": int(result.sum()), "effects": ["Threshold", "Islands"]}
    finally:
        editor.setActiveEffectByName("")
        editor.setMRMLScene(None)
        editor.deleteLater()
        slicer.mrmlScene.RemoveNode(parameters)


def _statistics(node, segment_id, source):
    import slicer
    import SegmentStatistics

    logic = SegmentStatistics.SegmentStatisticsLogic()
    param = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScriptedModuleNode")
    try:
        logic.setParameterNode(param)
        param.SetParameter("Segmentation", node.GetID())
        param.SetParameter("ScalarVolume", source.GetID())
        param.SetParameter("visibleSegmentsOnly", "False")
        for plugin in logic.plugins:
            name = type(plugin).__name__
            param.SetParameter(name + ".enabled", str(name == "LabelmapSegmentStatisticsPlugin"))
        logic.computeStatistics()
        values = logic.getStatistics()
        voxels = int(values[segment_id, "LabelmapSegmentStatisticsPlugin.voxel_count"])
        ml = float(values[segment_id, "LabelmapSegmentStatisticsPlugin.volume_cm3"])
        import math

        require(
            voxels == int(_mask(node, segment_id, source).sum())
            and math.isclose(ml, voxels * math.prod(source.GetSpacing()) / 1000, rel_tol=1e-4),
            "Statistics mismatch. Review the geometry.",
        )
        return {"voxels": voxels, "mask_ml": round(ml, 3)}
    finally:
        slicer.mrmlScene.RemoveNode(param)


class CTDrafts:
    """At most two independent review nodes, each removable only while unchanged."""

    def __init__(self):
        self.source = self.stamp = self.focus = None
        self.review = "not_prepared"
        self.nodes = {}

    def owned(self):
        return (
            self.source is not None
            and _source_stamp(self.source) == self.stamp
            and all(_node_stamp(n, s) == version for n, s, version in self.nodes.values())
        )

    def state(self):
        return {"focus": self.review, "targets": list(self.nodes), "modified": not self.owned()}

    def binding(self):
        return [
            _source_stamp(self.source),
            *[
                (_node_stamp(n, s), n.GetDisplayNode().GetMTime() if n.GetDisplayNode() else None)
                for n, s, _ in self.nodes.values()
            ],
        ]

    def undo(self):
        require(self.nodes and self.owned(), "No unchanged CT draft available to undo")
        target = next(reversed(self.nodes))
        node, seg, _ = self.nodes[target]
        # Clear only the provider-created segment. Do not remove user nodes.
        node.GetSegmentation().RemoveSegment(seg)
        node.GetScene().RemoveNode(node)
        del self.nodes[target]
        count = sum(int(_mask(n, s, self.source).sum()) for n, s, _ in self.nodes.values())
        return {"verified": True, "undone": target, "draft_voxels": count, "targets": list(self.nodes)}

    def run(self, source, module, target):
        require(source is not None, "Observe a slice with the original CT background first")
        if self.source:
            require(
                self.source == source and self.owned(),
                "CT source or draft changed. Review before starting a new session.",
            )
        if module == "Volumes":
            if self.source is None:
                self.prepare(source)
            else:
                self.show_brain_window(source, self.focus)
            return {
                "module": module,
                "preset": "CT-Brain",
                "focus": self.review,
                "candidate_slice_ijk": self.focus[1] if self.focus else None,
                "note": "A focus requires review. No clear focus cannot rule out hemorrhage.",
            }
        require(self.source is not None, "First use Volumes and observe the brain window")
        if module == "SegmentEditor":
            require(target in ("skull", "hematoma_candidate"), "Choose a CT draft target")
            require(target not in self.nodes, "Draft already exists. Observe or undo it first.")
            if target != "skull" and self.focus is None:
                return {
                    "module": module,
                    "target": target,
                    "created": False,
                    "reason": self.review,
                    "note": "No unambiguous target. Request a human seed or a different CT. Do not substitute a global threshold.",
                }
            return {"module": module, **self.create(target)}
        require(module == "SegmentStatistics" and self.nodes, "No draft available for statistics")
        return {
            "module": module,
            "verified": True,
            "measurements": {t: _statistics(n, s, source) for t, (n, s, _) in self.nodes.items()},
        }

    def prepare(self, source):
        import slicer
        import vtk
        import numpy as np

        data = source.GetImageData()
        stamp = _source_stamp(source)
        sx, sy, sz = source.GetSpacing()
        require(
            stamp
            and data.GetNumberOfScalarComponents() == 1
            and data.GetExtent()[::2] == (0, 0, 0)
            and data.GetNumberOfPoints() <= 64 * 1024**2
            and min(sx, sy, sz) > 0,
            "Use an untransformed, zero-based scalar CT up to 64 Mi voxels",
        )
        matrix = vtk.vtkMatrix4x4()
        source.GetIJKToRASMatrix(matrix)
        require(abs(matrix.GetElement(2, 2)) / sz > 0.90, "Requires a near-axial acquisition")
        lo, hi = data.GetScalarRange()
        require(-5000 <= lo < -300 and 650 < hi <= 65535, "Raw values do not match this CT demo")
        array = slicer.util.arrayFromVolume(source)
        require(np.isfinite(array).all(), "Non-finite CT values")
        focus, review = find_focus(array, source.GetSpacing())
        self.show_brain_window(source, focus)
        self.focus, self.review = focus, review
        self.source, self.stamp = source, stamp

    @staticmethod
    def show_brain_window(source, focus):
        import slicer
        import vtk

        d = source.GetDisplayNode()
        require(d, "Missing volume display node")
        require(
            slicer.modules.volumes.logic().ApplyVolumeDisplayPreset(d, "CT_BRAIN"),
            "Missing CT-Brain preset",
        )
        require(abs(d.GetWindow() - 100) < 1 and abs(d.GetLevel() - 50) < 1, "CT brain preset unavailable")
        if focus:
            matrix = vtk.vtkMatrix4x4()
            source.GetIJKToRASMatrix(matrix)
            ras = matrix.MultiplyPoint((*focus[1], 1))
            slicer.vtkMRMLSliceNode.JumpAllSlices(
                slicer.mrmlScene, *ras[:3], slicer.vtkMRMLSliceNode.OffsetJumpSlice
            )

    def create(self, target):
        import slicer
        import vtk

        skull = target == "skull"
        label = "Skull preview" if skull else "Hematoma candidate - review"
        color = (0.94, 0.84, 0.64) if skull else (0.96, 0.16, 0.1)
        scene = slicer.mrmlScene
        node = scene.AddNewNodeByClass("vtkMRMLSegmentationNode", "SlicerAgent - " + label)
        try:
            node.CreateDefaultDisplayNodes()
            node.SetReferenceImageGeometryParameterFromVolumeNode(self.source)
            seg = node.GetSegmentation().AddEmptySegment("", label, color)
            info = _editor(self.source, node, seg, target, None if skull else self.focus[0])
            node.CreateClosedSurfaceRepresentation()
            mesh = vtk.vtkPolyData()
            node.GetClosedSurfaceRepresentation(seg, mesh)
            require(mesh.GetNumberOfCells() > 0, "No 3D surface")
            d = node.GetDisplayNode()
            d.SetOpacity3D(0.25 if skull else 1.0)
            d.SetOpacity2DFill(0.15 if skull else 0.45)
            d.SetVisibility3D(True)
            version = _node_stamp(node, seg)
            require(version and self.owned(), "Draft changed while creating surface")
            self.nodes[target] = (node, seg, version)
        except Exception:
            scene.RemoveNode(node)
            raise
        manager = slicer.app.layoutManager()
        if skull and manager.threeDViewCount:
            view = manager.threeDWidget(0).threeDView()
            view.resetFocalPoint()
            renderer = view.renderWindow().GetRenderers().GetFirstRenderer()
            camera = renderer.GetActiveCamera()
            camera.SetPosition(0, 500, 0)
            camera.SetFocalPoint(0, 0, 0)
            camera.SetViewUp(0, 0, 1)
            renderer.ResetCamera(mesh.GetBounds())
            camera.Azimuth(-27)
            camera.Elevation(12)
            camera.OrthogonalizeViewUp()
            camera.Zoom(1.27)
            renderer.ResetCameraClippingRange()
            view.forceRender()
        return {
            "verified": True,
            "target": target,
            "created": True,
            "surface_cells": mesh.GetNumberOfCells(),
            "review_required": True,
            **info,
        }


def dispatch(*, scene, source_id, targets):
    """Reconstruct on the authenticated Slicer thread, without any storage or transfer operations."""
    import slicer

    from .case_scene import catalog
    from .computer_use import Refused

    current = catalog()
    result = dict(source_id=source_id, requested=targets, complete=False, review_required=True, drafts={})
    names = {"skull": "Skull preview", "hematoma_candidate": "Hematoma candidate - review"}
    if (not isinstance(targets, list) or not 1 <= len(targets) <= 2
            or not all(isinstance(t, str) and t in names for t in targets)
            or len(set(targets)) != len(targets)):
        raise ValueError("Invalid CT draft targets")
    if current["scene"] != scene:
        return dict(result, reason="scene_changed")
    row = next((item for item in current["items"] if item["id"] == source_id), None)
    source = slicer.mrmlScene.GetNodeByID(source_id)
    if (not row or row["cls"] != "vtkMRMLScalarVolumeNode" or row["kind"] != "image"
            or source is None or source.GetClassName() != row["cls"]):
        return dict(result, reason="select_original_scalar_CT")
    # Never replace a prior reconstruction, including a manually edited draft.
    for item in current["items"]:
        if item["kind"] != "seg" or item["reference"] != source_id:
            continue
        labels = item["detail"].split(" · ")
        if any(names[t] in labels or item["name"] == "SlicerAgent - " + names[t] for t in targets):
            return dict(result, reason="existing_draft_review_first", existing_id=item["id"])

    work = CTDrafts()
    try:
        prepared = work.run(source, "Volumes", None)
        details = {}
        for target in targets:
            info = work.run(source, "SegmentEditor", target)
            if info.get("created"):
                details[target] = info
            else:
                result["reason"] = info["reason"]
        if details:
            stats = work.run(source, "SegmentStatistics", None)
            require(work.owned() and stats["verified"], "Draft changed during verification")
            for target, info in details.items():
                node = work.nodes[target][0]
                counts = stats["measurements"][target]
                require(info["verified"] and info["surface_cells"] > 0
                        and counts["voxels"] == info["voxels"] > 0
                        and node.GetNodeReferenceID("referenceImageGeometryRef") == source_id,
                        "Incomplete CT draft verification")
                result["drafts"][target] = dict(id=node.GetID(), surface_cells=info["surface_cells"], **counts)
        if "hematoma_candidate" in targets:
            result["focus"] = prepared["focus"]
        result["complete"] = set(result["drafts"]) == set(targets)
    except Refused as exc:
        # Retain any draft already created. Unexpected exceptions are handled by the bridge.
        result["reason"] = str(exc)
    return result
