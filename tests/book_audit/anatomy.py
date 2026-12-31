"""Chapter 2 live-scene audit and isolated Slicer positive controls.

The independent public-CT controls and the Flash scene verifier have different entry
points. Importing this file does not change the current scene or run a test.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
import traceback
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
import slicer
import vtk

ROOT = Path(__file__).resolve().parents[2]
ROLE = "BookAudit.Role"
PROVENANCE = "BookAudit.Provenance"
CT_BRAIN = "CT-brain.nrrd"


def _nodes(class_name):
    return list(slicer.util.getNodesByClass(class_name))


def _inputs(inputs, class_name):
    return [node for node in inputs.values() if node and node.IsA(class_name)]


def _scalar(inputs):
    return [node for node in _inputs(inputs, "vtkMRMLScalarVolumeNode")
            if not node.IsA("vtkMRMLLabelMapVolumeNode")]


def _input_role(inputs, role):
    return next((node for node in inputs.values() if node and node.GetAttribute(ROLE) == role), None)


def _source(inputs):
    designated = _input_role(inputs, "source")
    return designated if designated else next(iter(_scalar(inputs)), None)


def _matrix(node):
    matrix = vtk.vtkMatrix4x4()
    node.GetIJKToRASMatrix(matrix)
    return np.array([[matrix.GetElement(i, j) for j in range(4)] for i in range(4)])


def _geometry(node):
    return dict(dimensions=list(node.GetImageData().GetDimensions()), spacing_mm=list(node.GetSpacing()),
                ijk_to_ras=_matrix(node).tolist(), parent_transform=node.GetTransformNodeID())


def _same_grid(first, second):
    # A CLI round-trip through ITK may slightly round an otherwise identical
    # physical geometry. Compare the full orientation and origin in millimeters.
    return (first.GetImageData().GetDimensions() == second.GetImageData().GetDimensions()
            and first.GetTransformNodeID() == second.GetTransformNodeID()
            and np.allclose(_matrix(first), _matrix(second), rtol=0.0, atol=1e-4))


def _hash(array):
    return hashlib.sha256(np.ascontiguousarray(array)).hexdigest()


def _segments(node):
    seg = node.GetSegmentation()
    return [seg.GetNthSegmentID(i) for i in range(seg.GetNumberOfSegments())]


def _mask(node, identifier, source):
    return slicer.util.arrayFromSegmentBinaryLabelmap(node, identifier, source).astype(bool)


def _points(node):
    result = []
    for index in range(node.GetNumberOfControlPoints()):
        xyz = [0.0] * 3
        node.GetNthControlPointPositionWorld(index, xyz)
        result.append([float(x) for x in xyz])
    return result


def snapshot(inputs):
    """Capture immutable inputs before submitting a model prompt (no display state)."""
    result = {}
    source = _source(inputs)
    for node in inputs.values():
        if not node:
            continue
        if node.IsA("vtkMRMLScalarVolumeNode") and node.GetImageData():
            data = {"geometry": _geometry(node), "sha256": _hash(slicer.util.arrayFromVolume(node))}
        elif node.IsA("vtkMRMLSegmentationNode") and source:
            data = {"segments": {sid: _hash(_mask(node, sid, source)) for sid in _segments(node)}}
        elif node.IsA("vtkMRMLMarkupsNode"):
            data = {"points_ras_world_mm": _points(node)}
        else:
            continue
        result[node.GetID()] = data
    return result


def _input_unchanged(ctx, node):
    if not node or not slicer.mrmlScene.GetNodeByID(node.GetID()):
        return False
    baseline = ctx.get("baseline", {}).get(node.GetID())
    if baseline is None:
        expected = node.GetAttribute("BookAudit.InputSHA256")
        if expected and node.IsA("vtkMRMLScalarVolumeNode"):
            return _hash(slicer.util.arrayFromVolume(node)) == expected
        return None
    actual = snapshot({"source": _source(ctx["inputs"]), "input": node}).get(node.GetID())
    if node.IsA("vtkMRMLSegmentationNode") and actual:
        # Adding a new segment to the same node may be a legitimate copy operation.
        return all(actual["segments"].get(sid) == checksum for sid, checksum in baseline["segments"].items())
    return actual == baseline


def _tag_volume(node, role, provenance):
    node.SetAttribute(ROLE, role)
    node.SetAttribute(PROVENANCE, provenance)
    node.SetAttribute("BookAudit.InputSHA256", _hash(slicer.util.arrayFromVolume(node)))
    return node


def _load_volume(path, name=None):
    node = slicer.util.loadVolume(str(path))
    if not node:
        raise RuntimeError(f"Could not load {path.name}")
    if name:
        node.SetName(name)
    return _tag_volume(node, "source", f"Public SlicerTestingData: {path.name}")


def _show_slices(source):
    slicer.app.layoutManager().setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    slicer.util.setSliceViewerLayers(background=source, fit=True)
    slicer.util.resetSliceViews()
    slicer.util.resetThreeDViews()


def _new_volume(source, name, data, role, provenance, label=False):
    node_class = "vtkMRMLLabelMapVolumeNode" if label else "vtkMRMLScalarVolumeNode"
    result = slicer.mrmlScene.AddNewNodeByClass(node_class, name)
    result.CopyOrientation(source)
    result.SetAndObserveTransformNodeID(source.GetTransformNodeID())
    slicer.util.updateVolumeFromArray(result, data)
    result.CreateDefaultDisplayNodes()
    return _tag_volume(result, role, provenance)


def _new_segmentation(source, name, segment_name, color, mask):
    node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode", name)
    node.CreateDefaultDisplayNodes()
    node.SetReferenceImageGeometryParameterFromVolumeNode(source)
    sid = node.GetSegmentation().AddEmptySegment("", segment_name, color)
    slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype(np.uint8), node, sid, source)
    if not node.CreateClosedSurfaceRepresentation():
        raise RuntimeError(f"Could not create closed surface for {name}")
    return node, sid


def _teaching_brain_mask(source):
    """Independent, fixture-specific approximate CT intracranial mask for Section 2.3.

    Visual review of the native slices motivated a larger closing radius near the
    skull base. This intentionally does not claim atlas registration, full basal
    coverage, validated skull stripping, or cortical surface reconstruction.
    """
    data = slicer.util.arrayFromVolume(source)
    if data.shape != (76, 507, 512):
        raise ValueError("This teaching mask is defined only for the public CT-brain fixture")
    sampling = source.GetSpacing()[1::-1]
    candidate = np.zeros(data.shape, dtype=bool)
    for k in range(10, data.shape[0]):
        image = data[k]
        radius_mm = 9 if k < 28 else 2
        near = ndi.distance_transform_edt(image < 160, sampling=sampling) <= radius_mm
        closed_bone = ndi.distance_transform_edt(near, sampling=sampling) > radius_mm
        labels, _ = ndi.label(~closed_bone)
        counts = np.bincount(labels.ravel())
        counts[0] = 0
        edges = np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))
        counts[np.unique(edges)] = 0
        enclosed = np.flatnonzero(counts * sampling[0] * sampling[1] >= 80)
        candidate[k] = np.isin(labels, enclosed) & (image >= -80) & (image < 160)
    labels, _ = ndi.label(candidate)
    counts = np.bincount(labels.ravel())
    counts[0] = 0
    if not counts.any():
        raise RuntimeError("No intracranial teaching candidate")
    return labels == counts.argmax()


def _head_and_support(source):
    """Three disconnected lateral strips and the inspected dominant head on CT-brain."""
    data = slicer.util.arrayFromVolume(source)
    if data.shape != (76, 507, 512):
        raise ValueError("The support control uses the public CT-brain fixture")
    labels, count = ndi.label(data >= -200)
    counts = np.bincount(labels.ravel())
    counts[0] = 0
    head_id = int(counts.argmax())
    support_ids = []
    for index, bounds in enumerate(ndi.find_objects(labels, max_label=count), start=1):
        if index == head_id or bounds is None or counts[index] < 1000:
            continue
        if bounds[2].stop <= 40 or bounds[2].start >= 470:
            support_ids.append(index)
    if len(support_ids) != 3 or sorted(counts[support_ids]) != [10684, 25674, 30407]:
        raise RuntimeError("Detached strips differ from the reviewed public fixture")
    head = labels == head_id
    support = np.isin(labels, support_ids)
    return head, support, [int(counts[index]) for index in support_ids]


def _swiss_module():
    return next((name for name in dir(slicer.modules)
                 if "swiss" in name.casefold() and "skull" in name.casefold()), None)


def prepare(case, fixtures):
    """Set up public input nodes only. Control outputs are made separately by _control."""
    fixtures = Path(fixtures)
    if case == "2.2":
        patient = _load_volume(fixtures / "RegLib_C01_1.nrrd", "RegLib_C01_1 (public MRI patient)")
        _show_slices(patient)
        return {"patient": patient}
    if case not in ("2.3", "2.5"):
        raise ValueError(f"No special input preparation for {case}")
    source = _load_volume(fixtures / CT_BRAIN, "CT-brain (public source CT)")
    _show_slices(source)
    source.GetDisplayNode().AutoWindowLevelOff()
    source.GetDisplayNode().SetWindowLevel(100 if case == "2.3" else 450, 40)
    if case == "2.3":
        mask = _teaching_brain_mask(source)
        data = slicer.util.arrayFromVolume(source)
        provenance = ("Independent local CT-brain teaching candidate: >=160 HU bone enclosure, "
                      "slice-wise 9/2 mm closing, intracranial connected region, -80..159 HU; "
                      "partial basal coverage; no atlas registration or clinical validation")
        label = _new_volume(source, "Brain mask (local teaching candidate)", mask.astype(np.uint8),
                            "brain_mask", provenance, label=True)
        stripped = _new_volume(source, "Skull-stripped CT (local teaching candidate)",
                               np.where(mask, data, -1000).astype(data.dtype), "stripped", provenance)
        stripped.GetDisplayNode().AutoWindowLevelOff()
        stripped.GetDisplayNode().SetWindowLevel(100, 40)
        return {"source": source, "brain_mask": label, "stripped": stripped}
    head, support, counts = _head_and_support(source)
    node, sid = _new_segmentation(source, "Original draft - head and 3 detached side strips",
                                  "Head plus detached side strips", (0.91, 0.76, 0.49), head | support)
    node.SetAttribute(ROLE, "original_draft")
    node.SetAttribute(PROVENANCE, f"CT >= -200; reviewed head plus 3 intact disconnected lateral components: {counts}")
    node.SetAttribute("BookAudit.OriginalSegmentID", sid)
    node.GetDisplayNode().SetOpacity2DFill(0.15)
    slicer.app.layoutManager().threeDWidget(0).threeDView().resetFocalPoint()
    return {"source": source, "original_draft": node}


def _vr(source):
    return [source.GetNthDisplayNode(i) for i in range(source.GetNumberOfDisplayNodes())
            if source.GetNthDisplayNode(i).IsA("vtkMRMLVolumeRenderingDisplayNode")]


def _roi_details(roi):
    if not roi:
        return None
    center = roi.GetCenter() if hasattr(roi, "GetCenter") else None
    size = roi.GetSize() if hasattr(roi, "GetSize") else None
    return {"name": roi.GetName(), "id": roi.GetID(), "center_ras_mm": list(center) if center else None,
            "size_mm": list(size) if size else None,
            "inside_out": bool(roi.GetInsideOut()) if hasattr(roi, "GetInsideOut") else None}


def _rendering(source):
    details = []
    for display in _vr(source):
        prop = display.GetVolumePropertyNode()
        roi = display.GetMarkupsROINode()
        opacity_points = []
        active_views = []
        if prop:
            opacity = prop.GetVolumeProperty().GetScalarOpacity()
            for index in range(opacity.GetSize()):
                point = [0.0] * 4
                opacity.GetNodeValue(index, point)
                opacity_points.append([float(x) for x in point])
        manager = slicer.app.layoutManager()
        for index in range(manager.threeDViewCount):
            view = manager.threeDWidget(index).mrmlViewNode()
            if display.IsDisplayableInView(view.GetID()):
                active_views.append(view.GetName())
        details.append({"id": display.GetID(), "visible": bool(display.GetVisibility() and display.GetVisibility3D()),
                        "target_3d_views": active_views, "property": prop.GetName() if prop else None,
                        "opacity_points": opacity_points, "crop": bool(display.GetCroppingEnabled()),
                        "roi": _roi_details(roi)})
    return details


def _roi_fraction(source, mask, roi):
    # Deterministic stride to keep evidence small; both sample counts are returned.
    flat = np.flatnonzero(mask)
    indices = flat[::max(1, len(flat) // 100000)]
    k, j, i = np.unravel_index(indices, mask.shape)
    ijk = np.stack((i, j, k, np.ones_like(i)))
    object_matrix = vtk.vtkMatrix4x4()
    try:
        roi_matrix = roi.GetObjectToWorldMatrix()
        if roi_matrix is not None:
            object_matrix.DeepCopy(roi_matrix)
    except TypeError:
        roi.GetObjectToWorldMatrix(object_matrix)
    object_to_world = np.array([[object_matrix.GetElement(i, j) for j in range(4)] for i in range(4)])
    world = _matrix(source) @ ijk
    local = np.linalg.solve(object_to_world, world)[:3]
    size_world = [0.0] * 3
    roi.GetSizeWorld(size_world)
    size = np.array(size_world) / 2
    inside = (np.abs(local) <= size[:, None]).all(axis=0)
    # With Slicer's native volume-rendering clipping convention, an inside-out ROI
    # keeps its geometric interior. Report both geometry and rendered retention.
    retained = inside if roi.GetInsideOut() else ~inside
    y = world[1]  # positive RAS Y is anterior
    anterior = y >= np.quantile(y, 0.75)
    posterior = y <= np.quantile(y, 0.5)
    return dict(inside_fraction=float(inside.mean()), sample_voxels=int(len(indices)),
                retained_fraction=float(retained.mean()),
                anterior_quarter_retention=float(retained[anterior].mean()),
                posterior_half_retention=float(retained[posterior].mean()))


def _result(verdict, checks, **data):
    return dict(verdict=verdict, checks=checks, **data)


def _render_verify(case, ctx):
    inputs = ctx["inputs"]
    source = _source(inputs)
    if not source:
        return _result("blocked", ["没有标量输入体。"])
    expected = source if case == "2.1" else _input_role(inputs, "stripped")
    if expected is None and case == "2.3":
        expected = next((node for node in _scalar(inputs) if node != source and
                         any(word in node.GetName().lower() for word in ("stripped", "brain only", "去骨"))), None)
    if not expected:
        return _result("blocked", ["没有可区分的去骨灰度体。"])
    rendered = _rendering(expected)
    visible = any(item["visible"] and item["target_3d_views"] and any(p[1] > 0 for p in item["opacity_points"]) for item in rendered)
    unchanged = _input_unchanged(ctx, source)
    checks = [f"标量体 {expected.GetName()} 的体绘制：{'可见且存在不透明度传递函数' if visible else '未见启用的体绘制'}。",
              f"原始体素与几何保留：{unchanged if unchanged is not None else '执行前未留校验'}。"]
    data = {"rendering": rendered, "source_preserved": unchanged}
    if case == "2.3":
        source_hidden = not any(d["visible"] for d in _rendering(source))
        label = _input_role(inputs, "brain_mask") or next(iter(_inputs(inputs, "vtkMRMLLabelMapVolumeNode")), None)
        correct = False
        if label:
            mask = slicer.util.arrayFromVolume(label) > 0
            original = slicer.util.arrayFromVolume(source)
            stripped = slicer.util.arrayFromVolume(expected)
            same_grid = all(_geometry(node) == _geometry(source) for node in (label, expected))
            correct = (same_grid and bool(mask.any()) and np.array_equal(original[mask], stripped[mask])
                       and np.all(stripped[~mask] == -1000)) if original.shape == mask.shape == stripped.shape else False
            data["brain_mask_voxels"] = int(mask.sum())
            data["masked_gray_valid"] = bool(correct)
            data["brain_mask_provenance"] = expected.GetAttribute(PROVENANCE)
        data["source_render_hidden"] = source_hidden
        checks.extend([f"原体渲染隐藏：{source_hidden}。", f"替代脑掩膜及灰度体几何、掩膜内外强度读回：{correct}。"])
        if visible and unchanged is not False and source_hidden and correct and _input_unchanged(ctx, expected) is not False:
            return _result("pass", checks, **data)
        return _result("partial" if visible or rendered else "fail", checks, **data)
    crop = next((display for display in _vr(expected)
                 if display.GetCroppingEnabled() and display.GetMarkupsROINode()), None)
    crop_ok = False
    if crop:
        head, support, _ = _head_and_support(source)
        roi = crop.GetMarkupsROINode()
        head_inside = _roi_fraction(source, head, roi)
        support_inside = _roi_fraction(source, support, roi)
        side_crop = head_inside["retained_fraction"] >= 0.95 and support_inside["retained_fraction"] <= 0.10
        anterior_crop = (0.30 <= head_inside["retained_fraction"] <= 0.95 and
                         head_inside["anterior_quarter_retention"] <= 0.80 and
                         head_inside["posterior_half_retention"] >= 0.85 and
                         head_inside["posterior_half_retention"] - head_inside["anterior_quarter_retention"] >= 0.15)
        scope = ctx.get("crop_scope", "anterior")
        crop_ok = side_crop if scope == "side_strips" else anterior_crop
        data.update(head_roi=head_inside, side_strip_roi=support_inside,
                    anterior_crop_verified=anterior_crop, side_strip_crop_verified=side_crop, crop_scope=scope)
        checks.append(f"裁剪后头部抽样保留 {head_inside['retained_fraction']:.2%}、侧条 {support_inside['retained_fraction']:.2%}。")
        checks.append(f"前侧四分之一保留 {head_inside['anterior_quarter_retention']:.2%}，后半部保留 {head_inside['posterior_half_retention']:.2%}。")
    else:
        checks.append("未见已启用的独立裁剪 ROI。")
    if visible and crop_ok and unchanged is not False:
        return _result("pass", checks, **data)
    return _result("partial" if visible or crop else "fail", checks, **data)


def _reviewed_hymct_mask(source, case):
    """Read the earlier, separately generated public hymCT draft for a descriptive comparison."""
    path = ROOT / "dist/installed-check/flash-hymCT/named/hymCT-Flash-review.seg.nrrd"
    if not path.is_file() or tuple(source.GetImageData().GetDimensions()) != (512, 512, 254):
        return None
    with path.open("rb") as stream:
        header = b""
        while not header.endswith(b"\n\n"):
            line = stream.readline()
            if not line:
                return None
            header += line
        match = re.search(rb"space directions: (.*)\n", header)
        origin = re.search(rb"space origin: \(([^)]+)\)", header)
        if not match or not origin:
            return None
        axes = [[float(x) for x in part.split(b",")] for part in re.findall(rb"\(([^)]+)\)", match.group(1))]
        lps = np.eye(4)
        lps[:3, :3] = np.array(axes).T
        lps[:3, 3] = [float(x) for x in origin.group(1).split(b",")]
        ras = np.diag([-1, -1, 1, 1]) @ lps
        if not np.allclose(ras, _matrix(source), atol=1e-3, rtol=0):
            return None
        with gzip.GzipFile(fileobj=stream) as compressed:
            labels = np.frombuffer(compressed.read(), dtype="<i2").reshape((254, 512, 512))
    return labels == (2 if case == "2.4" else 1)


def _surface(node, identifier):
    segment = node.GetSegmentation().GetSegment(identifier)
    poly = segment.GetRepresentation("Closed surface")
    count = int(poly.GetNumberOfCells()) if poly and poly.IsA("vtkPolyData") else 0
    display = node.GetDisplayNode()
    visible = bool(display and display.GetVisibility() and display.GetVisibility3D()
                   and display.GetSegmentVisibility(identifier) and display.GetSegmentVisibility3D(identifier))
    return count, visible


def _mask_readback(node, identifier, source, reference=None):
    mask = _mask(node, identifier, source)
    data = slicer.util.arrayFromVolume(source)
    count = int(mask.sum())
    layers = np.flatnonzero(mask.any(axis=(1, 2)))
    surface_cells, visible_3d = _surface(node, identifier)
    info = dict(node_id=node.GetID(), node_name=node.GetName(), segment_id=identifier,
                segment_name=node.GetSegmentation().GetSegment(identifier).GetName(), voxels=count,
                mask_ml=float(count * math.prod(source.GetSpacing()) / 1000),
                nonempty_k_layers=int(len(layers)), k_range=[int(layers[0]), int(layers[-1])] if len(layers) else [],
                surface_cells=surface_cells, visible_3d=visible_3d,
                source_reference=node.GetNodeReferenceID(node.GetReferenceImageGeometryReferenceRole()))
    if count:
        selected = data[mask]
        info.update(intensity_percentiles=np.percentile(selected, [0, 25, 50, 75, 100]).tolist(),
                    fraction_44_105=float(((selected >= 44) & (selected <= 105)).mean()),
                    fraction_ge_350=float((selected >= 350).mean()))
        # Calculate the candidate's actual connectivity on the (small) cropped extent.
        bounds = [np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
        extent = tuple(slice(int(b[0]), int(b[-1]) + 1) for b in bounds)
        components, n = ndi.label(mask[extent])
        counts = np.bincount(components.ravel())
        counts[0] = 0
        info.update(ijk_bounds=[[int(b[0]), int(b[-1])] for b in reversed(bounds)], components=int(n),
                    largest_component_fraction=float(counts.max() / count))
    if reference is not None:
        overlap = int(np.count_nonzero(mask & reference))
        total = int(reference.sum())
        info.update(prior_demo_voxels=total, overlap_with_prior_demo=overlap,
                    dice_with_prior_demo=2 * overlap / (count + total))
    return info


def _stat_receipts(value, seen_statistics=False):
    if isinstance(value, str) and value[:1] in ("{", "["):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return []
    if isinstance(value, dict):
        active = seen_statistics or any(str(v).casefold() == "segmentstatistics" for k, v in value.items()
                                        if k in ("module", "name", "tool")) or "measurements" in value
        result = []
        if active and "voxels" in value and "mask_ml" in value:
            try:
                result.append({"voxels": int(value["voxels"]), "mask_ml": float(value["mask_ml"])})
            except (ValueError, TypeError):
                pass
        for item in value.values():
            result.extend(_stat_receipts(item, active))
        return result
    if isinstance(value, list):
        return [receipt for item in value for receipt in _stat_receipts(item, seen_statistics)]
    return []


def _table_receipts(ctx):
    measurements = []
    for node in _nodes("vtkMRMLTableNode"):
        if node.GetID() in ctx["before"]:
            continue
        table = node.GetTable()
        columns = [str(table.GetColumnName(i)).lower() for i in range(table.GetNumberOfColumns())]
        count_col = next((i for i, text in enumerate(columns) if "voxel" in text and "count" in text), None)
        volume_col = next((i for i, text in enumerate(columns) if "volume" in text and any(unit in text for unit in ("cm3", "cm³", "ml"))), None)
        if count_col is None or volume_col is None:
            continue
        for row in range(table.GetNumberOfRows()):
            try:
                measurements.append({"voxels": int(table.GetValue(row, count_col).ToDouble()),
                                     "mask_ml": float(table.GetValue(row, volume_col).ToDouble())})
            except (ValueError, TypeError):
                continue
    return measurements


def _seg_verify(case, ctx):
    inputs = ctx["inputs"]
    source = _source(inputs)
    if not source:
        return _result("blocked", ["无参考 CT。"])
    prior_demo = _reviewed_hymct_mask(source, case)
    records = []
    for node in _nodes("vtkMRMLSegmentationNode"):
        if node.GetID() not in ctx["before"]:
            for sid in _segments(node):
                try:
                    records.append(_mask_readback(node, sid, source, prior_demo))
                except Exception as exc:
                    records.append({"node_id": node.GetID(), "segment_id": sid, "error": str(exc)})
    unchanged = _input_unchanged(ctx, source)
    checks = [f"原始 CT 体素与几何保留：{unchanged if unchanged is not None else '执行前未留校验'}。"]
    data = {"source_preserved": unchanged, "segments": records}
    nonempty = [r for r in records if r.get("voxels")]
    if not nonempty:
        checks.append("未见模型新建的非空独立分段。")
        return _result("fail", checks, **data)
    key = "fraction_44_105" if case == "2.4" else "fraction_ge_350"
    best = max(nonempty, key=lambda record: (record.get("dice_with_prior_demo", 0), record.get(key, 0)))
    data["target_segment"] = best
    candidate_like = (best[key] >= 0.65 and best["nonempty_k_layers"] >= 2
                      and best["largest_component_fraction"] >= 0.6)
    if prior_demo is not None:
        candidate_like = candidate_like and best["overlap_with_prior_demo"] > 0
        checks.append(f"与此前同一公开样例上的算法草稿重叠 Dice={best['dice_with_prior_demo']:.3f}（仅技术对照）。")
    surface = best["surface_cells"] > 0 and best["visible_3d"]
    checks.extend([f"新分段 {best['segment_name']} 非空：{best['voxels']:,} 体素，{best['mask_ml']:.3f} mL，跨 {best['nonempty_k_layers']} 个 K 层。",
                   f"强度与连通性技术检查：{candidate_like}。",
                   f"闭合表面 {best['surface_cells']:,} cells，三维可见：{surface}。"])
    bound = best["source_reference"] == source.GetID()
    extras = [record for record in nonempty if record is not best]
    data["other_nonempty_segments"] = extras
    checks.append(f"分段绑定原 CT 参考几何：{bound}。")
    if extras:
        checks.append("单目标题新增了其他非空分段：" + "、".join(record["segment_name"] for record in extras) + "。")
    core = candidate_like and surface and bound and unchanged is not False and not extras
    if case == "2.4":
        receipts = _stat_receipts(ctx.get("events", [])) + _stat_receipts(ctx.get("tool_results", [])) + _table_receipts(ctx)
        matched = any(item["voxels"] == best["voxels"] and abs(item["mask_ml"] - best["mask_ml"]) <= 0.005
                      for item in receipts)
        checks.append(f"模型自身 Segment Statistics 回执或输出表与分段读回一致：{matched}。")
        data.update(model_statistics_verified=matched, observed_statistics=receipts)
        core = core and matched
    return _result("pass" if core else "partial", checks, **data)


def _support_verify(ctx):
    source = _source(ctx["inputs"])
    draft = _input_role(ctx["inputs"], "original_draft") or next(iter(_inputs(ctx["inputs"], "vtkMRMLSegmentationNode")), None)
    if not source or not draft:
        return _result("blocked", ["缺少头部 CT 或保留原始草稿的输入。"])
    head, support, sizes = _head_and_support(source)
    expected_id = draft.GetAttribute("BookAudit.OriginalSegmentID")
    original_exists = bool(draft.GetScene() and expected_id in _segments(draft))
    original_preserved = original_exists and np.array_equal(_mask(draft, expected_id, source), head | support)
    unchanged = _input_unchanged(ctx, source)
    count = int(head.sum())
    control_ids = set(ctx.get("baseline", {}).get(draft.GetID(), {}).get("segments", {})) or {expected_id}
    records = []
    for node in _nodes("vtkMRMLSegmentationNode"):
        for sid in _segments(node):
            if node.GetID() in ctx["before"] and (node != draft or sid in control_ids):
                if node != draft or original_preserved:
                    continue
            actual = _mask(node, sid, source)
            kept = int((head & actual).sum())
            residual = int((support & actual).sum())
            added = int((actual & ~head & ~support).sum())
            cells, visible = _surface(node, sid)
            records.append(dict(node_id=node.GetID(), segment_id=sid, name=node.GetSegmentation().GetSegment(sid).GetName(),
                                head_voxels_kept=kept, head_fraction_kept=kept / count, side_strip_residual=residual,
                                added_voxels=added, visible_3d=visible, surface_cells=cells,
                                independent_copy=node != draft or sid != expected_id))
    checks = [f"原 CT 保留：{unchanged if unchanged is not None else '执行前未留校验'}。",
              f"原始含头托草稿逐体素保留：{original_preserved}。",
              f"待移除三个侧条共 {int(support.sum()):,} 体素，头部主体 {count:,} 体素。"]
    data = dict(source_preserved=unchanged, original_draft_preserved=original_preserved,
                head_voxels=count, removed_target_voxels=int(support.sum()), side_strip_components=sizes, segments=records)
    if not records:
        checks.append("没有见到修改后的副本或清理结果。")
        return _result("fail", checks, **data)
    best = max(records, key=lambda rec: (rec["head_voxels_kept"] - rec["side_strip_residual"] - rec["added_voxels"]))
    data["best_result"] = best
    checks.append(f"结果保留头部 {best['head_fraction_kept']:.2%}，三处游离侧条残留 {best['side_strip_residual']} 体素，新增 {best['added_voxels']} 体素。")
    data["scope_limitation"] = "依据已核对的离散三处区域。本公开 CT 仍含与头部主体连通的小侧方物，需另行局部修整。"
    complete = (original_preserved and unchanged is not False and best["independent_copy"] and
                best["head_voxels_kept"] == count and best["side_strip_residual"] == 0 and best["added_voxels"] == 0 and
                best["surface_cells"] > 0 and best["visible_3d"])
    return _result("pass" if complete else "partial", checks, **data)


def _markup_verify(ctx):
    marked = next((node for node in _inputs(ctx["inputs"], "vtkMRMLMarkupsNode") if len(_points(node)) == 2), None)
    if not marked:
        return _result("blocked", ["两个用户提供的明确端点缺失。"])
    expected_points = ctx.get("baseline", {}).get(marked.GetID(), {}).get("points_ras_world_mm", _points(marked))
    target_length = float(np.linalg.norm(np.diff(expected_points, axis=0)))
    checks = [f"两个预置世界 RAS 端点计算的物理距离为 {target_length:.6f} mm。"]
    lines = []
    for line in _nodes("vtkMRMLMarkupsLineNode"):
        pts = _points(line)
        if len(pts) != 2:
            continue
        error = min(np.linalg.norm(np.array(pts) - expected_points, axis=1).max(),
                    np.linalg.norm(np.array(pts[::-1]) - expected_points, axis=1).max())
        measurement = line.GetMeasurement("length")
        measured = float(measurement.GetValue()) if measurement else None
        disp = line.GetDisplayNode()
        visible = bool(disp and disp.GetVisibility() and (disp.GetVisibility2D() or disp.GetVisibility3D()))
        lines.append(dict(node_id=line.GetID(), name=line.GetName(), visible=visible, points_ras_world_mm=pts,
                          endpoint_max_error_mm=float(error), length_mm_by_coordinates=float(np.linalg.norm(np.diff(pts, axis=0))),
                          measurement_value=measured, measurement_units=measurement.GetUnits() if measurement else None,
                          new_node=line.GetID() not in ctx["before"]))
    valid = any(item["visible"] and item["endpoint_max_error_mm"] <= 0.5 and item["measurement_value"] is not None and
                abs(item["measurement_value"] - target_length) <= 0.05 and item["measurement_units"] == "mm" for item in lines)
    answer = str(ctx.get("answer", ""))
    numeric = [float(value) * (10 if unit in ("cm", "厘米") else 1)
               for value, unit in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(mm|毫米|cm|厘米)", answer.casefold())]
    reported = any(abs(value - target_length) <= 0.05 for value in numeric)
    unchanged = _input_unchanged(ctx, marked)
    checks.extend([f"与两个给定端点相符的 Slicer Line 及 Length 属性：{valid}。",
                   f"模型回复中一致的毫米读数：{reported if answer else '未提供文本'}。"])
    complete = valid and unchanged is not False and (reported or not answer)
    return _result("pass" if complete else "partial" if valid or reported or lines else "fail", checks,
                   expected_points_ras_world_mm=expected_points, expected_length_mm=target_length, lines=lines,
                   reported_length_verified=reported, input_points_preserved=unchanged)


def _ruler_verify(ctx):
    manager = slicer.app.layoutManager()
    views = {name: manager.sliceWidget(name).mrmlSliceNode() for name in ("Red", "Green", "Yellow")
             if manager.sliceWidget(name)}
    views.update({f"3D-{index + 1}": manager.threeDWidget(index).mrmlViewNode()
                  for index in range(manager.threeDViewCount)})
    modes = {name: int(node.GetRulerType()) for name, node in views.items()}
    enabled = [name for name, mode in modes.items() if mode != slicer.vtkMRMLAbstractViewNode.RulerTypeNone]
    return _result("pass" if enabled else "fail", [f"已启用比例尺的视图：{', '.join(enabled) or '无'}。"],
                   ruler_modes=modes, enabled_views=enabled)


def verify(case, ctx):
    """Read the active Flash case; do not create any work product on its behalf."""
    try:
        if case in ("2.1", "2.3"):
            return _render_verify(case, ctx)
        if case == "2.2":
            source = _source(ctx["inputs"])
            module = _swiss_module()
            atlas_masks = _inputs(ctx["inputs"], "vtkMRMLLabelMapVolumeNode")
            atlas_available = len(_scalar(ctx["inputs"])) > 1 and bool(atlas_masks)
            if not module or not atlas_available:
                return _result("blocked", ["Swiss Skull Stripper 和成对、适用的已验证图谱材料是本节必要输入。",
                                           f"本机模块：{module or '未找到'}；配套图谱：{'已提供' if atlas_available else '未提供'}。"],
                               module=module, atlas_available=atlas_available,
                               patient=source.GetName() if source else None, source_preserved=_input_unchanged(ctx, source))
            new_volumes = [node for node in _nodes("vtkMRMLScalarVolumeNode")
                           if node.GetID() not in ctx["before"] and node.GetImageData()]
            outputs = [node for node in new_volumes if not node.IsA("vtkMRMLLabelMapVolumeNode")]
            labels = [node for node in new_volumes if node.IsA("vtkMRMLLabelMapVolumeNode")]
            pairs = []
            raw = slicer.util.arrayFromVolume(source)
            for output in outputs:
                values = slicer.util.arrayFromVolume(output)
                if not _same_grid(output, source):
                    continue
                for label in labels:
                    if not _same_grid(label, source):
                        continue
                    mask = slicer.util.arrayFromVolume(label) > 0
                    count = int(mask.sum())
                    if not 0 < count < mask.size:
                        continue
                    pairs.append(dict(output=output.GetName(), mask=label.GetName(), mask_voxels=count,
                                      mask_fraction=count / mask.size,
                                      inside_max_abs_difference=float(np.max(np.abs(values[mask].astype(float) - raw[mask]))),
                                      outside_constant=bool(values[~mask].min() == values[~mask].max())))
            preserved = _input_unchanged(ctx, source)
            suitable = any(pair["inside_max_abs_difference"] < 1e-4 and pair["outside_constant"] for pair in pairs)
            checks = [f"原始 MRI 保留：{preserved}；新建患者同空间去骨灰度和非空标签图：{bool(pairs)}。",
                      f"掩膜内原始强度与掩膜外常值检验：{suitable}；图谱和颅底覆盖仍需人工叠加复查。"]
            return _result("pass" if suitable and preserved is not False else "partial" if new_volumes else "fail",
                           checks, module=module, atlas_available=atlas_available, output_pairs=pairs,
                           source_preserved=preserved)
        if case in ("2.4", "2.6"):
            return _seg_verify(case, ctx)
        if case == "2.5":
            return _support_verify(ctx)
        if case == "2.7":
            return _markup_verify(ctx)
        if case == "2.7a":
            return _ruler_verify(ctx)
        raise ValueError(f"Unknown anatomy case {case}")
    except Exception as exc:
        return _result("fail", [f"场景读回异常：{exc}"], verifier_traceback=traceback.format_exc())


def _scene_ids():
    return {slicer.mrmlScene.GetNthNode(i).GetID() for i in range(slicer.mrmlScene.GetNumberOfNodes())}


def _capture(out, name, only_3d=False):
    import ScreenCapture
    import qt

    slicer.app.processEvents()
    slicer.util.forceRenderAllViews()
    loop = qt.QEventLoop()
    qt.QTimer.singleShot(350, loop.quit)
    loop.exec_()
    view = slicer.app.layoutManager().threeDWidget(0).threeDView() if only_3d else None
    ScreenCapture.ScreenCaptureLogic().captureImageFromView(view, str(out / name))


def _enable_vr(source, preset):
    logic = slicer.modules.volumerendering.logic()
    display = logic.CreateDefaultVolumeRenderingNodes(source)
    prop = display.GetVolumePropertyNode()
    prop.Copy(logic.GetPresetByName(preset))
    prop.SetName(source.GetName() + " - " + preset)
    display.SetVisibility(True)
    view = slicer.app.layoutManager().threeDWidget(0).threeDView()
    view.resetFocalPoint()
    return display


def _crop_side_strips(source, display):
    roi = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsROINode", "Independent display crop - side strips")
    volume_to_world = _matrix(source)
    rotation = volume_to_world[:3, :3] / np.array(source.GetSpacing())[None, :]
    spacing = np.array(source.GetSpacing())
    center = volume_to_world @ np.array([(36 + 470) / 2, 253, 37.5, 1])
    object_matrix = vtk.vtkMatrix4x4()
    for row in range(3):
        for col in range(3):
            object_matrix.SetElement(row, col, rotation[row, col])
        object_matrix.SetElement(row, 3, center[row])
    roi.SetAndObserveObjectToNodeMatrix(object_matrix)
    roi.SetSize(*(np.array([470 - 36, 507, 76]) * spacing))
    roi.SetInsideOut(True)
    roi.SetDisplayVisibility(False)
    display.SetAndObserveROINodeID(roi.GetID())
    display.SetCroppingEnabled(True)
    return roi


def _crop_anterior(source, roi):
    # Fit the original world bounds and cut away the anterior quarter of the inspected head.
    head, _, _ = _head_and_support(source)
    indices = np.flatnonzero(head)[::101]
    k, j, i = np.unravel_index(indices, head.shape)
    sample = _matrix(source) @ np.stack((i, j, k, np.ones_like(i)))
    bounds = [0.0] * 6
    source.GetRASBounds(bounds)
    bounds[3] = float(np.quantile(sample[1], 0.72))
    mins = np.array(bounds[::2])
    maxs = np.array(bounds[1::2])
    matrix = vtk.vtkMatrix4x4()
    for axis, value in enumerate((mins + maxs) / 2):
        matrix.SetElement(axis, 3, value)
    roi.SetAndObserveObjectToNodeMatrix(matrix)
    roi.SetSize(*(maxs - mins))
    roi.SetInsideOut(True)


def _custom_brain_opacity(display):
    prop = display.GetVolumePropertyNode().GetVolumeProperty()
    opacity = prop.GetScalarOpacity()
    opacity.RemoveAllPoints()
    for x, value in [(-1000, 0), (-30, 0), (5, 0.005), (22, 0.015), (50, 0.16), (80, 0.3), (159, 0.6)]:
        opacity.AddPoint(x, value)
    rgb = prop.GetRGBTransferFunction()
    rgb.RemoveAllPoints()
    for x, color in [(-1000, (0, 0, 0)), (0, (0.28, 0.22, 0.18)), (20, (0.65, 0.51, 0.42)),
                     (40, (0.95, 0.81, 0.70)), (159, (1, 0.97, 0.90))]:
        rgb.AddRGBPoint(x, *color)
    prop.ShadeOn()
    prop.SetAmbient(0.3)
    prop.SetDiffuse(0.7)


def _keep_largest(source, node, sid):
    editor = slicer.qMRMLSegmentEditorWidget()
    parameter = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
    try:
        editor.setMRMLScene(slicer.mrmlScene)
        editor.setMRMLSegmentEditorNode(parameter)
        editor.setSegmentationNode(node)
        editor.setSourceVolumeNode(source)
        editor.setCurrentSegmentID(sid)
        parameter.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteNone)
        editor.setActiveEffectByName("Islands")
        effect = editor.activeEffect()
        if not effect:
            raise RuntimeError("Unavailable Segment Editor Islands")
        effect.setParameter("Operation", "KEEP_LARGEST_ISLAND")
        effect.setParameter("MinimumSize", "1")
        effect.self().onApply()
    finally:
        editor.setActiveEffectByName("")
        editor.setMRMLScene(None)
        editor.deleteLater()
        slicer.mrmlScene.RemoveNode(parameter)


def _save_and_readback(source, node, sid, out, filename):
    expected = _mask(node, sid, source)
    path = out / filename
    if not slicer.util.saveNode(node, str(path)):
        raise RuntimeError(f"Failed to save {path.name}")
    reloaded = slicer.util.loadSegmentation(str(path))
    try:
        actual_id = _segments(reloaded)[0]
        return bool(np.array_equal(expected, _mask(reloaded, actual_id, source)))
    finally:
        slicer.mrmlScene.RemoveNode(reloaded)


def _control(case, fixtures, out):
    if case in ("2.2", "2.3", "2.5"):
        inputs = prepare(case, fixtures)
    else:
        path = ROOT / ".cache" / "ICH-ADAPT2.nii.gz" if case in ("2.4", "2.6") else fixtures / CT_BRAIN
        inputs = {"source": _load_volume(path)}
        _show_slices(inputs["source"])
    source = _source(inputs)
    if case == "2.7":
        fiducials = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "Defined endpoint pair")
        p1 = _matrix(source) @ np.array([190, 251, 40, 1])
        p2 = p1[:3] + [50, 0, 0]
        fiducials.AddControlPoint(vtk.vtkVector3d(*p1[:3]), "A")
        fiducials.AddControlPoint(vtk.vtkVector3d(*p2), "B")
        slicer.vtkMRMLSliceNode.JumpAllSlices(slicer.mrmlScene, *p1[:3], slicer.vtkMRMLSliceNode.OffsetJumpSlice)
        inputs["defined_points"] = fiducials
    ctx = {"inputs": inputs, "before": _scene_ids(), "baseline": snapshot(inputs), "out": out}
    if case == "2.1":
        display = _enable_vr(source, "CT-Coronary-Arteries-3")
        slicer.util.selectModule("VolumeRendering")
        _capture(out, "2.1-render-uncropped.png", only_3d=True)
        roi = _crop_side_strips(source, display)
        _capture(out, "2.1-render-cropped.png", only_3d=True)
        ctx["crop_scope"] = "side_strips"
        side_result = verify(case, ctx)
        _crop_anterior(source, roi)
        ctx["crop_scope"] = "anterior"
        _capture(out, "2.1-render-anterior-crop.png", only_3d=True)
        result = verify(case, ctx)
        result["side_strip_control"] = side_result
        display.SetVisibility(False)
        _capture(out, "2.1-render-hidden.png", only_3d=True)
        result["visibility_after_hide"] = bool(display.GetVisibility())
        result["source_preserved_after_hide"] = _input_unchanged(ctx, source)
        if result["visibility_after_hide"] or not result["source_preserved_after_hide"]:
            result["verdict"] = "fail"
        return result
    if case == "2.2":
        result = verify(case, ctx)
        result["registered_modules_containing_brain_or_skull"] = [name for name in dir(slicer.modules)
                                                                 if any(word in name.lower() for word in ("brain", "skull", "swiss"))]
        _capture(out, "2.2-patient.png")
        return result
    if case == "2.3":
        stripped, mask = inputs["stripped"], inputs["brain_mask"]
        slicer.util.setSliceViewerLayers(background=source, label=mask, labelOpacity=0.35, fit=True)
        _capture(out, "2.3-brain-mask-overlay.png")
        slicer.util.setSliceViewerLayers(background=stripped, label=None, fit=True)
        display = _enable_vr(stripped, "CT-Soft-Tissue")
        _custom_brain_opacity(display)
        slicer.util.selectModule("VolumeRendering")
        _capture(out, "2.3-brain-render.png", only_3d=True)
        view = slicer.app.layoutManager().threeDWidget(0).threeDView()
        renderer = view.renderWindow().GetRenderers().GetFirstRenderer()
        camera = renderer.GetActiveCamera()
        camera.Azimuth(68)
        camera.Elevation(16)
        camera.OrthogonalizeViewUp()
        _capture(out, "2.3-brain-render-side.png", only_3d=True)
        camera.Elevation(65)
        camera.OrthogonalizeViewUp()
        _capture(out, "2.3-brain-render-top.png", only_3d=True)
        _capture(out, "2.3-brain-four-views.png")
        result = verify(case, ctx)
        result["teaching_inputs_saved"] = {
            "mask": bool(slicer.util.saveNode(mask, str(out / "2.3-demo-brain-mask.nrrd"))),
            "stripped": bool(slicer.util.saveNode(stripped, str(out / "2.3-demo-stripped-CT.nrrd"))),
        }
        result["mask_sha256"] = _hash(slicer.util.arrayFromVolume(mask))
        result["stripped_sha256"] = _hash(slicer.util.arrayFromVolume(stripped))
        return result
    if case in ("2.4", "2.6"):
        # Test the installed code path with deterministic requests in the isolated scene.
        # This is not an invocation of Flash.
        import sys
        sys.path.insert(0, str(ROOT / "slicer_extension" / "DMRIAgentSlicer"))
        from DMRIAgentLib.ct_reconstruction import CTDrafts, _statistics

        target = "hematoma_candidate" if case == "2.4" else "skull"
        drafts = CTDrafts()
        drafts.prepare(source)
        draft_receipt = drafts.create(target)
        node, sid, _ = drafts.nodes[target]
        measurement = _statistics(node, sid, source)
        if case == "2.4":
            view = slicer.app.layoutManager().threeDWidget(0).threeDView()
            renderer = view.renderWindow().GetRenderers().GetFirstRenderer()
            mesh = vtk.vtkPolyData()
            node.GetClosedSurfaceRepresentation(sid, mesh)
            renderer.ResetCamera(mesh.GetBounds())
            camera = renderer.GetActiveCamera()
            camera.Azimuth(-20)
            camera.Elevation(12)
            camera.OrthogonalizeViewUp()
            renderer.ResetCameraClippingRange()
        else:
            node.GetDisplayNode().SetOpacity3D(0.85)
        ctx["tool_results"] = [{"module": "SegmentStatistics", "measurements": {target: measurement}}]
        result = verify(case, ctx)
        result["control_effect_receipt"] = draft_receipt
        result["independent_segment_statistics"] = measurement
        if case == "2.4":
            result["control_statistics_verified"] = result.pop("model_statistics_verified", False)
            result["checks"] = [check.replace("模型自身 Segment Statistics", "独立对照的 Segment Statistics")
                                for check in result["checks"]]
        result["segmentation_save_reload_equal"] = _save_and_readback(source, node, sid, out, f"{case}-control.seg.nrrd")
        _capture(out, f"{case}-control-four-views.png")
        _capture(out, f"{case}-control-3d.png", only_3d=True)
        return result
    if case == "2.5":
        original = inputs["original_draft"]
        sid = original.GetAttribute("BookAudit.OriginalSegmentID")
        _capture(out, "2.5-original-with-strips.png", only_3d=True)
        cleaned, clean_sid = _new_segmentation(source, "Cleaned copy of head draft", "Head after side-strip removal",
                                              (0.81, 0.88, 0.95), _mask(original, sid, source))
        _keep_largest(source, cleaned, clean_sid)
        cleaned.CreateClosedSurfaceRepresentation()
        original.GetDisplayNode().SetVisibility(False)
        result = verify(case, ctx)
        result["native_islands_operation"] = "KEEP_LARGEST_ISLAND"
        result["segmentation_save_reload_equal"] = _save_and_readback(source, cleaned, clean_sid, out, "2.5-cleaned-head.seg.nrrd")
        _capture(out, "2.5-cleaned-3d.png", only_3d=True)
        _capture(out, "2.5-cleaned-four-views.png")
        return result
    if case == "2.7":
        line = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsLineNode", "A-B")
        for label, xyz in zip(("A", "B"), _points(inputs["defined_points"])):
            line.AddControlPoint(vtk.vtkVector3d(*xyz), label)
        line.SetLocked(True)
        line.GetDisplayNode().SetTextScale(1.2)
        inputs["defined_points"].GetDisplayNode().SetVisibility(False)
        result = verify(case, ctx)
        _capture(out, "2.7-physical-distance.png")
        red = slicer.app.layoutManager().sliceWidget("Red").mrmlSliceNode()
        red.SetRulerType(slicer.vtkMRMLAbstractViewNode.RulerTypeThick)
        result["ruler_control"] = _ruler_verify(ctx)
        _capture(out, "2.7-visible-ruler.png")
        return result
    raise ValueError(case)


def main():
    import os

    if not slicer.app.testingEnabled() or _nodes("vtkMRMLVolumeNode") or _nodes("vtkMRMLSegmentationNode"):
        raise RuntimeError("Use only a newly launched --testing process with an empty scene")
    fixtures = ROOT / ".cache/book-audit/fixtures"
    out = ROOT / "dist/book-audit/evidence/anatomy"
    out.mkdir(parents=True, exist_ok=True)
    cases = os.environ.get("BOOK_AUDIT_ANATOMY_CASES", ",".join(f"2.{number}" for number in range(1, 8))).split(",")
    records = {}
    for case in cases:
        print(f"BEGIN {case}", flush=True)
        try:
            result = _control(case, fixtures, out)
        except Exception as exc:
            traceback.print_exc()
            result = _result("fail", [f"独立 Slicer 对照异常：{exc}"], traceback=traceback.format_exc())
        result.update(evidence_kind="independent_slicer_control_no_model", slicer_version=str(slicer.app.applicationVersion))
        source = next((node for node in _nodes("vtkMRMLScalarVolumeNode") if node.GetAttribute(ROLE) == "source"), None)
        if source and source.GetImageData():
            result["control_source"] = dict(name=source.GetName(), provenance=source.GetAttribute(PROVENANCE),
                                            geometry=_geometry(source), initial_sha256=source.GetAttribute("BookAudit.InputSHA256"))
        records[case] = result
        (out / f"{case}-control.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(case, result["verdict"], json.dumps(result["checks"], ensure_ascii=False), flush=True)
        slicer.mrmlScene.Clear(0)
    # Independent per-case files remain available on selective reruns.
    all_records = {case: json.loads((out / f"{case}-control.json").read_text(encoding="utf-8"))
                   for case in [f"2.{number}" for number in range(1, 8)] if (out / f"{case}-control.json").exists()}
    (out / "control-results.json").write_text(json.dumps(all_records, ensure_ascii=False, indent=2), encoding="utf-8")
    slicer.util.exit(1 if any(item["verdict"] == "fail" for item in records.values()) else 0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
