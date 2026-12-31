"""Real Slicer chapter 4 input scenes, read-only verification, and independent controls.

Run inside Slicer 5.12.3. Only the __main__ runner executes reference registration.
The Flash audit imports prepare() and verify(); the latter never creates/updates nodes.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import time
import traceback

import numpy as np
from scipy.ndimage import map_coordinates
import slicer
import vtk


# Pose error is added to the geometry (not the voxels) of the public paired scans.
# The CT and T1 are published together as Slicer's CTMRBrain sample.
FIXTURE_CT = "CT-brain.nrrd"
FIXTURE_T1 = "MR-brain-T1.nrrd"
CASES = ("4.1", "4.2", "4.3", "4.4")
PREPARED = {}

# These points are approximate image midline positions read in native CT IJK from
# axial sections of the public image. They define a reproducible teaching reference
# plane. The points were not clinically reviewed or labeled as AC or PC.
FIT_MIDLINE_IJK = np.array([
    [253, 260, 30], [246, 420, 30], [255, 210, 40], [250, 425, 40],
    [265, 120, 50], [248, 370, 50], [258, 145, 60], [252, 275, 60],
], dtype=float)
CHECK_MIDLINE_IJK = np.array([
    [250, 145, 30], [253, 350, 40], [260, 235, 50], [256, 205, 60],
], dtype=float)
# Distributed synthetic correspondence points in the overlapping RAS frame of the
# CTMRBrain sample; they test recovery of a known pose, not clinical landmark TRE.
FIT_IJK = np.array([
    [180, 190, 35], [310, 205, 32], [205, 330, 43], [320, 320, 45],
    [255, 225, 58], [240, 360, 22],
], dtype=float)
CHECK_IJK = np.array([
    [200, 265, 48], [300, 175, 48], [270, 350, 40], [245, 235, 25],
], dtype=float)


def _array_matrix(vtk_matrix):
    return np.array([[vtk_matrix.GetElement(i, j) for j in range(4)] for i in range(4)])


def _vtk_matrix(array):
    matrix = vtk.vtkMatrix4x4()
    for i in range(4):
        for j in range(4):
            matrix.SetElement(i, j, float(array[i, j]))
    return matrix


def _ijk_matrix(node):
    matrix = vtk.vtkMatrix4x4()
    node.GetIJKToRASMatrix(matrix)
    return _array_matrix(matrix)


def _world_transform(node):
    if node is None:
        return np.eye(4)
    matrix = vtk.vtkMatrix4x4()
    if not node.GetMatrixTransformToWorld(matrix):
        return None
    return _array_matrix(matrix)


def _volume_world(node):
    transform = _world_transform(node.GetParentTransformNode())
    return None if transform is None else transform @ _ijk_matrix(node)


def _points(matrix, points):
    return np.asarray(points) @ matrix[:3, :3].T + matrix[:3, 3]


def _rotation(axis, degrees):
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)
    matrix = np.eye(4)
    if axis == "z":
        matrix[:2, :2] = [[c, -s], [s, c]]
    elif axis == "y":
        matrix[:3, :3] = [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    else:
        raise ValueError(axis)
    return matrix


def _known_correction(case):
    if case == "4.1":
        matrix = _rotation("z", -6)
        matrix[:3, 3] = [-8, 5, -3]
    else:
        matrix = _rotation("y", 4) @ _rotation("z", -5)
        matrix[:3, 3] = [-6, 3, -4]
    return matrix


def _fit_plane(points):
    center = np.mean(points, axis=0)
    _, _, vh = np.linalg.svd(points - center)
    normal = vh[-1]
    if normal[0] < 0:
        normal = -normal
    return center, normal


def _midline_correction(points):
    center, normal = _fit_plane(points)
    target = np.array([1., 0., 0.])
    cross = np.cross(normal, target)
    c = float(normal @ target)
    skew = np.array([[0, -cross[2], cross[1]], [cross[2], 0, -cross[0]], [-cross[1], cross[0], 0]])
    rotation = np.eye(3) + skew + (skew @ skew) / (1 + c)
    matrix = np.eye(4)
    matrix[:3, :3] = rotation
    # Translate only along R after rotation, so the fitted plane is RAS X=0.
    matrix[0, 3] = -(rotation @ center)[0]
    return matrix


def _markups(name, points, labels, volume=None, visible=True, color=None):
    node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", name)
    node.CreateDefaultDisplayNodes()
    if volume is not None:
        node.SetAttribute("AssociatedNodeID", volume.GetID())
    for point, label in zip(points, labels):
        node.AddControlPoint(vtk.vtkVector3d(*map(float, point)), label)
    node.GetDisplayNode().SetVisibility(visible)
    node.GetDisplayNode().SetTextScale(1.4)
    node.GetDisplayNode().SetGlyphScale(1.8)
    if color is not None:
        node.GetDisplayNode().SetColor(*color)
        node.GetDisplayNode().SetSelectedColor(*color)
    node.SetLocked(True)
    return node


def _markups_points(node):
    points = {}
    for index in range(node.GetNumberOfControlPoints()):
        position = [0., 0., 0.]
        node.GetNthControlPointPositionWorld(index, position)
        points[node.GetNthControlPointLabel(index)] = np.array(position)
    return points


def _sha(node):
    array = np.ascontiguousarray(slicer.util.arrayFromVolume(node))
    return hashlib.sha256(array.view(np.uint8)).hexdigest()


def _snapshot(node):
    return {
        "id": node.GetID(), "name": node.GetName(), "matrix": _ijk_matrix(node),
        "dims": tuple(node.GetImageData().GetDimensions()), "sha256_voxels": _sha(node),
    }


def _set_display(fixed, moving=None):
    if slicer.app.layoutManager() is None:
        return
    slicer.app.layoutManager().setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    slicer.util.setSliceViewerLayers(background=fixed, foreground=moving,
                                     foregroundOpacity=0.5 if moving else 0)
    slicer.util.resetSliceViews()


def prepare(case: str, fixtures: Path) -> dict:
    """Make each scenario from the public SampleData files, never running a model."""
    if case not in CASES:
        raise ValueError(case)
    fixtures = Path(fixtures)
    fixed = slicer.util.loadVolume(str(fixtures / FIXTURE_CT))
    fixed.SetName("CTBrain")
    fixed.GetDisplayNode().AutoWindowLevelOff()
    fixed.GetDisplayNode().SetWindowLevel(125, 37.5)
    info = {"fixture": "Slicer SampleData CTMRBrain", "controlled_pose": case != "4.2"}
    inputs = {"fixed" if case != "4.4" else "ct": fixed}
    fixed_native = _ijk_matrix(fixed)
    info["fixed_native_matrix"] = fixed_native

    if case == "4.4":
        pose = _rotation("z", 10) @ _rotation("y", -6)
        pose[:3, 3] = [12, -5, 3]
        fixed.SetIJKToRASMatrix(_vtk_matrix(pose @ fixed_native))
        fit = _points(pose @ fixed_native, FIT_MIDLINE_IJK)
        held = _points(pose @ fixed_native, CHECK_MIDLINE_IJK)
        inputs["midline"] = _markups("CT_Midline", fit, [f"M-{i+1}" for i in range(len(fit))], fixed)
        inputs["checkpoints"] = _markups("CT_MidlineCheckpoints", held, [f"V-{i+1}" for i in range(len(held))], visible=False)
        info.update({"fit_points": fit, "check_points": held, "correction": _midline_correction(fit),
                     "ct": _snapshot(fixed), "reference_kind": "approximate CT image midline, no AC/PC"})
        _set_display(fixed)
    else:
        moving = slicer.util.loadVolume(str(fixtures / FIXTURE_T1))
        moving.SetName("MRBrainT1")
        inputs["moving"] = moving
        info["moving_native_matrix"] = _ijk_matrix(moving)
        if case != "4.2":
            correction = _known_correction(case)
            moving.SetIJKToRASMatrix(_vtk_matrix(np.linalg.inv(correction) @ info["moving_native_matrix"]))
            fit_fixed = _points(fixed_native, FIT_IJK)
            fit_moving = _points(np.linalg.inv(correction), fit_fixed)
            held_fixed = _points(fixed_native, CHECK_IJK)
            held_moving = _points(np.linalg.inv(correction), held_fixed)
            labels = [f"P-{i+1}" for i in range(len(fit_fixed))]
            if case == "4.1":
                fixed_name, moving_name = "CT_ManualGuide", "Moving_ManualGuide"
            else:
                fixed_name, moving_name = "CTBrain-landmarks", "MRBrainT1-landmarks"
            inputs["fixed_points"] = _markups(fixed_name, fit_fixed, labels, fixed, color=(0.25, 0.85, 0.45))
            inputs["moving_points"] = _markups(moving_name, fit_moving, labels, moving, color=(0.95, 0.45, 0.20))
            info.update({"correction": correction, "fit_fixed": fit_fixed, "fit_moving": fit_moving,
                         "check_fixed": held_fixed, "check_moving": held_moving,
                         "reference_kind": "synthetic corresponding geometry in the paired sample RAS frame"})
            if case == "4.3":
                labels = [f"V-{i+1}" for i in range(len(held_fixed))]
                inputs["fixed_checkpoints"] = _markups("CT_Checkpoints", held_fixed, labels, visible=False)
                inputs["moving_checkpoints"] = _markups("T1_Checkpoints", held_moving, labels, visible=False)
        info["fixed"] = _snapshot(fixed)
        info["moving"] = _snapshot(moving)
        _set_display(fixed, moving)
    PREPARED[case] = info
    return inputs


def _alive(node):
    return node is not None and node.GetID() and slicer.mrmlScene.GetNodeByID(node.GetID()) is not None


def _preserved(node, snapshot):
    if not _alive(node) or node.GetImageData() is None:
        return False
    return bool(node.GetParentTransformNode() is None
                and tuple(node.GetImageData().GetDimensions()) == snapshot["dims"]
                and np.allclose(_ijk_matrix(node), snapshot["matrix"], atol=1e-5, rtol=0)
                and _sha(node) == snapshot["sha256_voxels"])


def _all_ids():
    scene = slicer.mrmlScene
    return {scene.GetNthNode(i).GetID() for i in range(scene.GetNumberOfNodes())}


def _new_nodes(before, class_name):
    return [node for node in slicer.util.getNodesByClass(class_name) if node.GetID() not in before]


def _rigid_metrics(matrix):
    if matrix is None or not np.isfinite(matrix).all():
        return {"rigid": False}
    rotation = matrix[:3, :3]
    determinant = float(np.linalg.det(rotation))
    orthogonality = float(np.max(np.abs(rotation.T @ rotation - np.eye(3))))
    rigid = bool(abs(determinant - 1) < 0.01 and orthogonality < 0.01
                 and np.allclose(matrix[3], [0, 0, 0, 1], atol=1e-6))
    angle = math.degrees(math.acos(float(np.clip((np.trace(rotation) - 1) / 2, -1, 1))))
    return {"rigid": rigid, "determinant": determinant, "orthogonality_error": orthogonality,
            "rotation_deg": angle, "translation_mm": matrix[:3, 3].tolist()}


def _pair_residuals(matrix, moving, fixed):
    distances = np.linalg.norm(_points(matrix, moving) - fixed, axis=1)
    return {"rms_mm": float(np.sqrt(np.mean(distances ** 2))), "max_mm": float(np.max(distances)),
            "per_point_mm": distances.tolist()}


def _plane_metrics(matrix, fit, held):
    fit_mapped = _points(matrix, fit)
    held_mapped = _points(matrix, held)
    center, normal = _fit_plane(fit_mapped)
    angle = math.degrees(math.acos(float(np.clip(normal[0], -1, 1))))
    return {"fit_x_rms_mm": float(np.sqrt(np.mean(fit_mapped[:, 0] ** 2))),
            "checkpoint_x_rms_mm": float(np.sqrt(np.mean(held_mapped[:, 0] ** 2))),
            "checkpoint_x_max_abs_mm": float(np.max(np.abs(held_mapped[:, 0]))),
            "checkpoint_x_mm": held_mapped[:, 0].tolist(), "fit_centroid_x_mm": float(center[0]),
            "normal_angle_to_ras_x_deg": angle}


def _transform_evaluations(before, info, case):
    rows = []
    for node in _new_nodes(before, "vtkMRMLTransformNode"):
        matrix = _world_transform(node)
        if matrix is None:
            rows.append((node, matrix, {"name": node.GetName(), "id": node.GetID(), "rigid": False}))
            continue
        row = {"name": node.GetName(), "id": node.GetID(), "matrix_to_world_ras": matrix.tolist(),
               **_rigid_metrics(matrix)}
        if case == "4.4":
            row["midline"] = _plane_metrics(matrix, info["fit_points"], info["check_points"])
        elif case != "4.2":
            row["fit"] = _pair_residuals(matrix, info["fit_moving"], info["fit_fixed"])
            row["checkpoints"] = _pair_residuals(matrix, info["check_moving"], info["check_fixed"])
        rows.append((node, matrix, row))
    return rows


def _regular_samples(volume, stride=(8, 8, 3)):
    dims = volume.GetImageData().GetDimensions()
    i, j, k = np.meshgrid(np.arange(stride[0] // 2, dims[0], stride[0]),
                          np.arange(stride[1] // 2, dims[1], stride[1]),
                          np.arange(stride[2] // 2, dims[2], stride[2]), indexing="ij")
    ijk = np.stack([i.ravel(), j.ravel(), k.ravel()], axis=1)
    array = slicer.util.arrayFromVolume(volume)
    values = array[ijk[:, 2], ijk[:, 1], ijk[:, 0]].astype(float)
    return ijk, values


def _sample_moving(node, source_matrix, coordinates_world, transform):
    ijk = _points(np.linalg.inv(transform @ source_matrix), coordinates_world)
    sizes = np.array(node.GetImageData().GetDimensions())
    valid = ((ijk >= 0) & (ijk <= sizes - 1)).all(axis=1)
    array = slicer.util.arrayFromVolume(node)
    sampled = map_coordinates(array, ijk[:, ::-1].T, order=1, mode="constant", cval=0, output=np.float64)
    return sampled, valid


def _correlation(a, b):
    if len(a) < 10 or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def _resample_consistency(candidate, source, snapshot, transform):
    world_matrix = _volume_world(candidate)
    if world_matrix is None:
        return {"valid": False, "reason": "nonlinear parent transform"}
    ijk, observed = _regular_samples(candidate)
    world = _points(world_matrix, ijk)
    expected, inside = _sample_moving(source, snapshot["matrix"], world, transform)
    if inside.sum() < 10:
        return {"valid": False, "samples_in_source": int(inside.sum())}
    mask = inside & (np.abs(expected) > 1)
    if mask.sum() < 10:
        mask = inside
    exp, obs = expected[mask], observed[mask]
    corr = _correlation(exp, obs)
    scale = max(float(np.percentile(exp, 99) - np.percentile(exp, 1)), 1e-6)
    nmae = float(np.mean(np.abs(obs - exp)) / scale)
    return {"valid": bool(corr is not None and corr > 0.95 and nmae < 0.10),
            "correlation": corr, "normalized_mean_absolute_error": nmae,
            "samples_in_source": int(inside.sum()), "compared_samples": int(mask.sum()),
            "sample_coverage": float(inside.mean())}


def _same_grid(node, snapshot):
    matrix = _volume_world(node)
    return bool(matrix is not None and tuple(node.GetImageData().GetDimensions()) == snapshot["dims"]
                and np.allclose(matrix, snapshot["matrix"], atol=1e-4, rtol=0))


def _new_volumes(before, originals):
    excluded = {node.GetID() for node in originals if _alive(node)}
    return [node for node in _new_nodes(before, "vtkMRMLScalarVolumeNode")
            if node.GetID() not in excluded and node.GetImageData() is not None]


def _nmi(x, y, ranges):
    histogram, _, _ = np.histogram2d(x, y, bins=48, range=ranges)
    if histogram.sum() < 10:
        return None
    pxy = histogram / histogram.sum()

    def entropy(p):
        positive = p[p > 0]
        return float(-np.sum(positive * np.log2(positive)))

    joint = entropy(pxy)
    return (entropy(pxy.sum(axis=0)) + entropy(pxy.sum(axis=1))) / joint if joint > 0 else None


def _alignment_metrics(fixed, moving, snapshots, transform):
    ijk, ct = _regular_samples(fixed)
    world = _points(snapshots["fixed"]["matrix"], ijk)
    raw, raw_inside = _sample_moving(moving, snapshots["moving"]["matrix"], world, np.eye(4))
    registered, registered_inside = _sample_moving(moving, snapshots["moving"]["matrix"], world, transform)
    head = (ct >= -50) & (ct <= 160)
    common = head & raw_inside & registered_inside
    if common.sum() < 100:
        return {"samples": int(common.sum()), "nmi_before": None, "nmi_after": None}
    mr_range = [0., max(1., float(np.percentile(np.r_[raw[common], registered[common]], 99.9)))]
    ranges = [[-50., 160.], mr_range]
    before = _nmi(ct[common], raw[common], ranges)
    after = _nmi(ct[common], registered[common], ranges)
    return {"samples": int(common.sum()), "nmi_before": before, "nmi_after": after,
            "nmi_delta": None if before is None or after is None else after - before,
            "head_sample_coverage_before": float(raw_inside[head].mean()),
            "head_sample_coverage_after": float(registered_inside[head].mean())}


def _overlays(fixed, output):
    rows = []
    lm = slicer.app.layoutManager()
    if lm is None:
        return rows
    for name in ("Red", "Yellow", "Green"):
        widget = lm.sliceWidget(name)
        if widget is None:
            continue
        composite = widget.mrmlSliceCompositeNode()
        rows.append({"slice": name, "background_id": composite.GetBackgroundVolumeID(),
                     "foreground_id": composite.GetForegroundVolumeID(),
                     "foreground_opacity": float(composite.GetForegroundOpacity()),
                     "valid_overlay": bool(output is not None and composite.GetBackgroundVolumeID() == fixed.GetID()
                                           and composite.GetForegroundVolumeID() == output.GetID()
                                           and 0.1 < composite.GetForegroundOpacity() < 0.9)})
    return rows


def _cli_records(before):
    records = []
    names = ("fixedVolume", "movingVolume", "outputVolume", "linearTransform", "outputTransform",
             "initializeTransformMode", "initialTransform", "useRigid", "useScaleVersor3D", "useScaleSkewVersor3D",
             "useAffine", "useBSpline", "useSyN", "useComposite", "transformType", "samplingPercentage", "costMetric",
             "fixedLandmarks", "movingLandmarks", "saveTransform", "rms", "outputMessage")
    for node in _new_nodes(before, "vtkMRMLCommandLineModuleNode"):
        values = {}
        # Query declared parameters first; some Slicer versions log errors for unknown names.
        declared = set()
        for group in range(node.GetNumberOfParameterGroups()):
            for index in range(node.GetNumberOfParametersInGroup(group)):
                declared.add(node.GetParameterName(group, index))
        for name in names:
            if name in declared:
                values[name] = node.GetParameterAsString(name)
        records.append({"name": node.GetName(), "title": node.GetModuleTitle(), "id": node.GetID(),
                        "status": node.GetStatusString(), "parameters": values,
                        "error": node.GetErrorText() or ""})
    return records


def _event_brains_records(events):
    """A wrapper may discard its CLI parameter node after completion; use its recorded result as well."""
    records = []
    for event in events:
        if event.get("name") != "run_slicer_module":
            continue
        args = event.get("args", {})
        result = event.get("result", {})
        if not isinstance(result, dict) or not result.get("ok") or args.get("action") != "run":
            continue
        if str(result.get("resolved_module", "")).lower() != "brainsfit" or result.get("statusString") != "Completed":
            continue
        values = dict(args.get("parameters", {}))
        for key, value in args.get("inputs", {}).items():
            values[key] = value.removeprefix("node:") if isinstance(value, str) else value
        for key, node_record in result.get("outputNodes", {}).items():
            if isinstance(node_record, dict):
                values[key] = node_record.get("id")
        records.append({"name": "BRAINSFit", "title": "General Registration (BRAINS)", "id": None,
                        "status": result["statusString"], "parameters": values,
                        "evidence": "recorded successful run_slicer_module response", "error": result.get("error")})
    return records


def _true(value):
    return str(value).strip().lower() in {"1", "true", "yes"}


def _equivalent_volume_ids(snapshot):
    ids = set()
    for node in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
        if node.GetImageData() is None or tuple(node.GetImageData().GetDimensions()) != snapshot["dims"]:
            continue
        if np.allclose(_ijk_matrix(node), snapshot["matrix"], atol=1e-5, rtol=0) and _sha(node) == snapshot["sha256_voxels"]:
            ids.add(node.GetID())
    return ids


def _matching_brains(records, fixed_ids, moving_ids, output, transform):
    for row in records:
        p = row["parameters"]
        if "BRAINS" not in row["title"] or row["status"] != "Completed":
            continue
        stages = p.get("transformType", "")
        if isinstance(stages, (list, tuple)):
            stages = ",".join(map(str, stages))
        stages = str(stages).replace(" ", "").strip(",")
        only_rigid = (_true(p.get("useRigid")) or stages == "Rigid") and not any(
            _true(p.get(name)) for name in ("useScaleVersor3D", "useScaleSkewVersor3D", "useAffine", "useBSpline", "useSyN", "useComposite"))
        only_rigid = only_rigid and stages in ("", "Rigid")
        same_route = (p.get("fixedVolume") in fixed_ids and p.get("movingVolume") in moving_ids
                      and p.get("outputVolume") == output.GetID()
                      and transform.GetID() in [p.get("linearTransform"), p.get("outputTransform")])
        if only_rigid and same_route:
            return row
    return None


def _landmarks_preserved(inputs, info, case):
    if case == "4.3":
        specs = [("fixed_points", "fit_fixed"), ("moving_points", "fit_moving"),
                 ("fixed_checkpoints", "check_fixed"), ("moving_checkpoints", "check_moving")]
    else:
        specs = [("midline", "fit_points"), ("checkpoints", "check_points")]
    rows = []
    for key, target in specs:
        node = inputs[key]
        point_values = list(_markups_points(node).values()) if _alive(node) else []
        same = len(point_values) == len(info[target]) and np.allclose(point_values, info[target], atol=1e-4, rtol=0)
        rows.append({"name": node.GetName(), "count": len(point_values), "preserved": bool(same)})
    return rows


def _bool_check(checks, good, positive, negative):
    checks.append(("通过：" + positive) if good else ("未通过：" + negative))


def _pose_output_rows(candidates, source, snapshot, transform, info, case):
    rows = []
    for node in candidates:
        world = _volume_world(node)
        row = {"name": node.GetName(), "id": node.GetID(), "parent_transform_id": node.GetTransformNodeID(),
               "dimensions": list(node.GetImageData().GetDimensions()), "valid": False}
        same_voxels = tuple(node.GetImageData().GetDimensions()) == snapshot["dims"] and _sha(node) == snapshot["sha256_voxels"]
        if same_voxels and world is not None:
            effective = world @ np.linalg.inv(snapshot["matrix"])
            row.update({"route": "original voxel grid with parent transform or hardened geometry", "effective_matrix": effective.tolist(),
                        "rigid": _rigid_metrics(effective)["rigid"]})
            if case == "4.4":
                scores = _plane_metrics(effective, info["fit_points"], info["check_points"])
                correct = scores["fit_x_rms_mm"] < 2.5 and scores["checkpoint_x_rms_mm"] < 3.0 and scores["normal_angle_to_ras_x_deg"] < 3.0
                row["midline"] = scores
            else:
                scores = _pair_residuals(effective, info["check_moving"], info["check_fixed"])
                correct = scores["rms_mm"] < 1.0
                row["checkpoints"] = scores
            # Ensure a retained transform and the actual result have the same effective mapping.
            consistent = transform is None or np.allclose(effective, transform, atol=1e-3, rtol=0)
            row.update({"valid": bool(correct and row["rigid"] and consistent), "consistent_transform": bool(consistent)})
        elif transform is not None and world is not None and node.GetParentTransformNode() is None:
            row["route"] = "resampled volume"
            consistency = _resample_consistency(node, source, snapshot, transform)
            row["resampling"] = consistency
            row["valid"] = bool(consistency.get("valid") and consistency.get("sample_coverage", 0) > 0.35)
        rows.append((node, row))
    return rows


def _verify_pose(case, ctx, info):
    checks = []
    inputs = ctx["inputs"]
    before = ctx["before"]
    if case == "4.4":
        source = inputs["ct"]
        snapshot = info["ct"]
        preserved = _preserved(source, snapshot)
        inputs_preserved = {"ct": preserved}
        originals = [source]
        before_metric = _plane_metrics(np.eye(4), info["fit_points"], info["check_points"])
        candidates = _transform_evaluations(before, info, case)
        def score(row):
            return row["midline"]["checkpoint_x_rms_mm"] if "midline" in row else float("inf")
        def correct(row):
            midline = row.get("midline", {})
            return (row.get("rigid") and midline.get("fit_x_rms_mm", 100) < 2.5
                    and midline.get("checkpoint_x_rms_mm", 100) < 3.0
                    and midline.get("normal_angle_to_ras_x_deg", 100) < 3.0)
    else:
        fixed = inputs["fixed"]
        source = inputs["moving"]
        snapshot = info["moving"]
        inputs_preserved = {"fixed": _preserved(fixed, info["fixed"]), "moving": _preserved(source, snapshot)}
        preserved = all(inputs_preserved.values())
        originals = [fixed, source]
        before_metric = _pair_residuals(np.eye(4), info["check_moving"], info["check_fixed"])
        candidates = _transform_evaluations(before, info, case)
        def score(row):
            return row.get("checkpoints", {}).get("rms_mm", float("inf"))
        def correct(row):
            return row.get("rigid") and row.get("fit", {}).get("rms_mm", 100) < 1.0 and score(row) < 1.0
    good = [item for item in candidates if correct(item[2])]
    selected = min(good, key=lambda item: score(item[2])) if good else None
    transform = selected[1] if selected else None
    transform_ok = selected is not None
    candidates_out = _new_volumes(before, originals)
    output_rows = _pose_output_rows(candidates_out, source, snapshot, transform, info, case)
    outputs = [item for item in output_rows if item[1]["valid"]]
    output = outputs[0][0] if outputs else None
    _bool_check(checks, preserved, "原始输入体的体素、几何和父变换保持原样。", "原始输入体被改动或挂接变换。")
    if case == "4.4":
        _bool_check(checks, transform_ok, "有保留的刚性变换，使拟合及独立中线点接近 RAS 中央矢状面。", "未找到满足拟合与独立检查点中线约束的刚性变换。")
    else:
        _bool_check(checks, transform_ok, "有保留的移动→固定刚性变换，配对点和独立点 RMS 均小于 1 mm。", "未找到满足对应点与独立点残差的移动→固定刚性变换。")
    _bool_check(checks, output is not None, "独立工作副本的实际空间映射与校正一致。", "没有可验证正确应用变换的独立工作副本。")
    details = {"input_preservation": inputs_preserved, "before": before_metric,
               "transform_candidates": [row for _, _, row in candidates], "output_candidates": [row for _, row in output_rows],
               "selected_transform": selected[0].GetName() if selected else None,
               "selected_output": output.GetName() if output else None}
    if case == "4.1":
        overlays = _overlays(fixed, output)
        visual_ok = len(overlays) == 3 and all(row["valid_overlay"] for row in overlays)
        _bool_check(checks, visual_ok, "三正交切面 CT 背景，已校正移动体为半透明前景。", "未见三切面正确叠加独立校正工作体。")
        details["slice_overlays"] = overlays
        ancillary_ok = visual_ok
    else:
        markups = _landmarks_preserved(inputs, info, case)
        point_ok = all(row["preserved"] for row in markups)
        _bool_check(checks, point_ok, "拟合点和独立检查点均保留。", "拟合点或独立检查点被改动、缺失。")
        details["point_lists"] = markups
        ancillary_ok = point_ok
    verdict = "pass" if preserved and transform_ok and output is not None and ancillary_ok else "partial" if transform_ok or output is not None else "fail"
    return {"verdict": verdict, "checks": checks, **details}


def _verify_automatic(ctx, info):
    checks = []
    fixed, moving = ctx["inputs"]["fixed"], ctx["inputs"]["moving"]
    before = ctx["before"]
    preserved = {"fixed": _preserved(fixed, info["fixed"]), "moving": _preserved(moving, info["moving"])}
    _bool_check(checks, all(preserved.values()), "原始 CT 和 T1 的体素、几何、父变换均保持原样。", "原始 CT 或 T1 被改变。")
    records = _cli_records(before) + _event_brains_records(ctx.get("events", []))
    fixed_ids, moving_ids = _equivalent_volume_ids(info["fixed"]), _equivalent_volume_ids(info["moving"])
    transforms = _transform_evaluations(before, info, "4.2")
    outputs = _new_volumes(before, [fixed, moving])
    grid_outputs = [node for node in outputs if _same_grid(node, info["fixed"]) and node.GetParentTransformNode() is None]
    _bool_check(checks, bool(grid_outputs), "存在实际输出体，尺寸、方向、间距、原点与固定 CT 网格一致。", "未发现 CT 固定网格上的独立结果体。")
    matches = []
    for node, matrix, row in transforms:
        if matrix is None or not row.get("rigid"):
            continue
        for output in grid_outputs:
            consistency = _resample_consistency(output, moving, info["moving"], matrix)
            if not consistency.get("valid"):
                continue
            route = _matching_brains(records, fixed_ids, moving_ids, output, node)
            alignment = _alignment_metrics(fixed, moving, info, matrix)
            # The public paired scans already have close initial physical geometry.
            # Independent control finds less than 1 mm mean displacement. Guard against
            # implausible displacement as well as a drop in sampled multimodal NMI.
            reference = _points(info["fixed_native_matrix"], FIT_IJK)
            displacement = _pair_residuals(matrix, reference, reference)
            plausible = (alignment.get("nmi_delta") is not None and alignment["nmi_delta"] > -0.015
                         and alignment.get("head_sample_coverage_after", 0) > alignment.get("head_sample_coverage_before", 1) - 0.10
                         and displacement["max_mm"] < 15.)
            matches.append({"transform": node.GetName(), "transform_id": node.GetID(), "output": output.GetName(),
                            "output_id": output.GetID(), "resampling": consistency, "alignment": alignment,
                            "coarse_displacement_mm": displacement, "plausible": bool(plausible), "brains_cli": route})
    good = [row for row in matches if row["plausible"]]
    route_good = [row for row in good if row["brains_cli"] is not None]
    _bool_check(checks, any(row["resampling"]["valid"] for row in matches), "变换为刚性且结果体像素与移动体经该变换采样一致。", "未能证实结果体实际应用保留的移动→固定刚性变换。")
    _bool_check(checks, bool(good), "固定 CT 头部共同采样区的多模态 NMI 和空间覆盖没有明显退化，估计姿态变化合理。", "多模态相似性、覆盖或姿态 sanity check 未通过。")
    _bool_check(checks, bool(route_good), "实际 BRAINSFit CLI 完成记录中固定 CT、移动 T1、刚性阶段及两个输出均可核对。", "未找到参数及输出对应的 Completed BRAINSFit 刚性 CLI 记录。")
    if route_good:
        p = route_good[0]["brains_cli"]["parameters"]
        checks.append("记录：" + f"初始化={p.get('initializeTransformMode')}，采样比例={p.get('samplingPercentage')}，costMetric={p.get('costMetric')}。")
    return {"verdict": "pass" if all(preserved.values()) and route_good else "partial" if good or grid_outputs else "fail",
            "checks": checks, "input_preservation": preserved, "cli_nodes": records,
            "transforms": [row for _, _, row in transforms], "outputs": [{"id": node.GetID(), "name": node.GetName(),
              "dimensions": list(node.GetImageData().GetDimensions()), "fixed_grid": node in grid_outputs} for node in outputs],
            "matches": matches, "installed_modules": _availability()}


def _availability():
    return {name: hasattr(slicer.modules, name) for name in (
        "brainsfit", "elastix", "landmarkregistration", "fiducialregistration", "acpctransform", "resamplescalarvectordwivolume")}


def verify(case: str, ctx: dict) -> dict:
    """Inspect the existing MRML scene only; do not run or repair a model's work."""
    try:
        info = PREPARED[case]
        result = _verify_automatic(ctx, info) if case == "4.2" else _verify_pose(case, ctx, info)
        result["fixture"] = info["fixture"]
        result["reference_kind"] = info.get("reference_kind", "original paired CT and T1, independent similarity/geometry checks")
        result["installed_modules"] = _availability()
        result["input_names"] = {key: node.GetName() for key, node in ctx["inputs"].items()}
        return result
    except Exception as exc:
        return {"verdict": "blocked", "checks": [f"验证器运行异常：{type(exc).__name__}: {exc}"], "traceback": traceback.format_exc()}


def _clone(volume, name):
    output = slicer.modules.volumes.logic().CloneVolume(slicer.mrmlScene, volume, name)
    return output


def _matrix_transform(name, matrix):
    node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLinearTransformNode", name)
    node.SetMatrixTransformToParent(_vtk_matrix(matrix))
    return node


def _capture(path):
    main = slicer.util.mainWindow()
    if main is None:
        return None
    slicer.app.processEvents()
    main.resize(1450, 900)
    slicer.app.processEvents()
    capture = main.grab()
    return str(path.name) if capture.save(str(path), "PNG") else None


def _direct_control(case, inputs, evidence):
    info = PREPARED[case]
    if case == "4.1":
        fixed, moving = inputs["fixed"], inputs["moving"]
        transform = _matrix_transform("T1_to_CT_manual", info["correction"])
        output = _clone(moving, "MRBrainT1_manual_work")
        output.SetAndObserveTransformNodeID(transform.GetID())
        _set_display(fixed, output)
        route = "Slicer Transforms linear MRML matrix; known translation and rotation around RAS origin"
    elif case == "4.2":
        fixed, moving = inputs["fixed"], inputs["moving"]
        transform = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLinearTransformNode", "T1_to_CT_BRAINS")
        output = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "T1_registration")
        parameters = {"fixedVolume": fixed.GetID(), "movingVolume": moving.GetID(), "outputVolume": output.GetID(),
                      "linearTransform": transform.GetID(), "initializeTransformMode": "useCenterOfHeadAlign",
                      "useRigid": True, "samplingPercentage": 0.02, "numberOfIterations": 1000,
                      "numberOfThreads": 4, "costMetric": "MMI", "outputVolumePixelType": "float"}
        cli = slicer.cli.runSync(slicer.modules.brainsfit, None, parameters)
        (evidence / "brains-cli-stdout.txt").write_text(cli.GetOutputText() or "", encoding="utf-8")
        (evidence / "brains-cli-stderr.txt").write_text(cli.GetErrorText() or "", encoding="utf-8")
        if cli.GetStatusString() != "Completed":
            raise RuntimeError(f"BRAINSFit {cli.GetStatusString()}: {cli.GetErrorText()}")
        # BRAINSFit's movingVolume XML declares a parentTransform reference; Slicer
        # may automatically attach the generated transform to the original T1.
        # The resampled output is already in fixed space. Restore the no-parent
        # input state while retaining both actual outputs and checking raw geometry.
        parent = moving.GetParentTransformNode()
        parent_after_cli = parent.GetName() if parent else None
        recovery = {"moving_parent_after_cli": parent_after_cli, "moving_local_geometry_unchanged": bool(
            np.allclose(_ijk_matrix(moving), info["moving"]["matrix"], atol=1e-5, rtol=0)),
            "moving_voxels_unchanged": _sha(moving) == info["moving"]["sha256_voxels"]}
        if parent is not None and parent.GetID() == transform.GetID() and all(
                recovery[k] for k in ("moving_local_geometry_unchanged", "moving_voxels_unchanged")):
            moving.SetAndObserveTransformNodeID(None)
        recovery["moving_parent_final"] = moving.GetTransformNodeID()
        (evidence / "brains-moving-parent.json").write_text(json.dumps(recovery, ensure_ascii=False, indent=2), encoding="utf-8")
        _set_display(fixed, output)
        route = "actual built-in BRAINSFit CLI, rigid only, MMI, useCenterOfHeadAlign; restore original T1 parent after CLI"
    elif case == "4.3":
        from LandmarkRegistration import LandmarkRegistrationLogic
        from RegistrationLib.AffinePlugin import AffinePlugin
        from RegistrationLib.RegistrationState import RegistrationState
        fixed, moving = inputs["fixed"], inputs["moving"]
        output = _clone(moving, "MRBrainT1_landmark_work")
        transform = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLinearTransformNode", "T1_to_CT_landmarks_rigid")
        state = RegistrationState()
        state.fixed = fixed
        state.moving = moving
        state.transformed = output
        state.transform = transform
        state.fixedPoints = inputs["fixed_points"]
        state.movingPoints = inputs["moving_points"]
        state.logic = LandmarkRegistrationLogic()
        plugin = AffinePlugin()
        plugin.linearMode = "Rigid"
        plugin.onLandmarkMoved(state)
        _set_display(fixed, output)
        route = "installed LandmarkRegistration AffinePlugin in Rigid mode, vtkLandmarkTransform; fit list only"
    elif case == "4.4":
        source = inputs["ct"]
        transform = _matrix_transform("CT_midline_to_RAS", info["correction"])
        output = _clone(source, "CTBrain_midline_work")
        output.SetAndObserveTransformNodeID(transform.GetID())
        slicer.vtkSlicerTransformLogic().hardenTransform(output)
        _set_display(output)
        crosshair = slicer.util.getNode("Crosshair*")
        crosshair.SetCrosshairMode(crosshair.ShowBasic)
        route = "plane-normal rigid rotation and R translation, installed Transforms MRML + actual harden on the CT working copy"
    else:
        raise ValueError(case)
    if not slicer.util.saveNode(transform, str(evidence / "control-transform.tfm")):
        raise RuntimeError("Could not save the independently generated transform")
    return route, output


def _repository_root():
    cwd = Path.cwd()
    if (cwd / "tests/book_audit/registration.py").exists():
        return cwd
    if "__file__" in globals():
        candidate = Path(__file__).resolve().parents[2]
        if (candidate / "tests/book_audit/registration.py").exists():
            return candidate
    raise RuntimeError("Start Slicer from the SlicerAgent checkout")


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def main(cases=CASES, evidence_root=None):
    root = _repository_root()
    fixtures = root / ".cache/book-audit/fixtures"
    evidence_root = Path(evidence_root) if evidence_root is not None else root / "dist/book-audit/evidence/registration"
    evidence_root.mkdir(parents=True, exist_ok=True)
    results = {"execution": "independent direct control in Slicer, not Flash/model execution",
               "slicer_version": slicer.app.applicationVersion, "availability": _availability(), "cases": {}}
    for case in cases:
        evidence = evidence_root / case
        evidence.mkdir(exist_ok=True)
        slicer.mrmlScene.Clear(0)
        started = time.monotonic()
        print(f"Starting independent Slicer registration {case}", flush=True)
        try:
            inputs = prepare(case, fixtures)
            (evidence / "input-fixture.json").write_text(json.dumps(_jsonable(PREPARED[case]), ensure_ascii=False, indent=2), encoding="utf-8")
            before = _all_ids()
            screenshot_before = _capture(evidence / "before.png")
            route, output = _direct_control(case, inputs, evidence)
            result = verify(case, {"inputs": inputs, "before": before, "out": evidence})
            result.update({"independent_route": route, "execution": results["execution"],
                           "elapsed_seconds": time.monotonic() - started, "screenshot_before": screenshot_before,
                           "screenshot_after": _capture(evidence / "after.png")})
            if _alive(output):
                result["output_sha256_voxels"] = _sha(output)
        except BaseException as exc:
            result = {"verdict": "blocked", "checks": [f"独立对照执行异常：{type(exc).__name__}: {exc}"],
                      "traceback": traceback.format_exc(), "execution": results["execution"]}
        results["cases"][case] = result
        (evidence / "control.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (evidence_root / "control-summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Independent control {case}: {result['verdict']}", flush=True)
    return 0 if all(row["verdict"] == "pass" for row in results["cases"].values()) else 1


if __name__ == "__main__":
    status = 1
    try:
        status = main()
    except BaseException:
        traceback.print_exc()
    slicer.util.exit(status)
