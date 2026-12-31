"""Independent native readback for the live case test. Only runs in the child test instance."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
import zipfile

import numpy as np
import qt
import slicer
import vtk
from vtk.util.numpy_support import vtk_to_numpy

ROOT = Path(os.environ["CASE_TEST_ROOT"])
RUN = Path(os.environ["CASE_TEST_RUN"])
sys.path[:0] = [str(ROOT), str(ROOT / "slicer_extension/DMRIAgentSlicer")]
from scripts.slicer_preview_scene import load_public_ct
from DMRIAgentLib.scene_server import SceneServerController
from DMRIAgentLib.ct_reconstruction import CTDrafts
from DMRIAgentLib import case_scene

CT = "原始头颅CT"
SKULL = "颅骨重建"
HEM = "血肿候选区"
SKIN = "头面部表面"
TX = "头部空间变换"
MARK = "复核标记"
ALL = [CT, SKULL, HEM, SKIN, TX, MARK]
PART = [SKULL, HEM, TX]
scene = slicer.mrmlScene
store = case_scene.library()


def matrix(fn):
    m = vtk.vtkMatrix4x4()
    fn(m)
    return slicer.util.arrayFromVTKMatrix(m).copy()


def settle():
    slicer.app.processEvents()
    slicer.util.forceRenderAllViews()
    slicer.app.processEvents()


def setup():
    assert slicer.app.testingEnabled() and store.root.resolve() == (RUN / "cases").resolve()
    assert not store.root.exists() and not case_scene.catalog()["items"]
    slicer.util.mainWindow().resize(1540, 960)
    ct = load_public_ct("ICH-ADAPT2")
    ct.SetName(CT)
    draft = CTDrafts()
    draft.run(ct, "Volumes", None)
    for key in ("skull", "hematoma_candidate"):
        draft.run(ct, "SegmentEditor", key)
    skull, hema = [draft.nodes[k][0] for k in ("skull", "hematoma_candidate")]
    skull.SetName(SKULL)
    hema.SetName(HEM)
    # A separate, deliberately excluded hidden surface. This is a software fixture.
    iso = vtk.vtkFlyingEdges3D()
    iso.SetInputData(ct.GetImageData())
    iso.SetValue(0, -250)
    part = vtk.vtkPolyDataConnectivityFilter()
    part.SetInputConnection(iso.GetOutputPort())
    part.SetExtractionModeToLargestRegion()
    clean = vtk.vtkCleanPolyData()
    clean.SetInputConnection(part.GetOutputPort())
    reduced = vtk.vtkQuadricDecimation()
    reduced.SetInputConnection(clean.GetOutputPort())
    reduced.SetTargetReduction(0.9)
    ras = vtk.vtkMatrix4x4()
    ct.GetIJKToRASMatrix(ras)
    transform = vtk.vtkTransform()
    transform.SetMatrix(ras)
    poly = vtk.vtkTransformPolyDataFilter()
    poly.SetTransform(transform)
    poly.SetInputConnection(reduced.GetOutputPort())
    poly.Update()
    face = scene.AddNewNodeByClass("vtkMRMLModelNode", SKIN)
    face.SetAndObservePolyData(poly.GetOutput())
    face.CreateDefaultDisplayNodes()
    face.GetDisplayNode().SetOpacity(0.35)
    face.GetDisplayNode().SetVisibility(0)
    fid = scene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", MARK)
    fid.CreateDefaultDisplayNodes()
    fid.AddControlPoint(19.0, -12.0, 6.0)
    fid.AddControlPoint(-26.0, 8.0, 11.0)
    fid.GetDisplayNode().SetVisibility(0)
    rigid = scene.AddNewNodeByClass("vtkMRMLLinearTransformNode", TX)
    xfm = vtk.vtkTransform()
    xfm.Translate(12.5, -8.0, 4.25)
    xfm.RotateZ(13)
    rigid.SetMatrixTransformToParent(xfm.GetMatrix())
    for node in (ct, skull, hema, face, fid):
        node.SetAndObserveTransformNodeID(rigid.GetID())
    slicer.util.setSliceViewerLayers(background=ct, fit=True)
    slicer.util.resetSliceViews()
    manager = slicer.app.layoutManager()
    if manager.threeDViewCount:
        manager.threeDWidget(0).threeDView().resetFocalPoint()
    settle()


def world_matrix(node):
    parent = node.GetParentTransformNode()
    return matrix(parent.GetMatrixTransformToWorld) if parent else np.eye(4)


def segmentation(node, source):
    obj = node.GetSegmentation()
    assert obj.GetNumberOfSegments() == 1
    sid = obj.GetNthSegmentID(0)
    segment = obj.GetSegment(sid)
    data = slicer.vtkOrientedImageData()
    assert node.GetBinaryLabelmapRepresentation(sid, data)
    inner = matrix(data.GetImageToWorldMatrix)
    affine = world_matrix(node) @ inner
    data_array = vtk_to_numpy(data.GetPointData().GetScalars()).reshape(data.GetDimensions()[::-1])
    # Compare within the original CT grid even if Slicer cropped the MRB labelmap on disk.
    ijk = np.vstack(np.nonzero(data_array)[::-1]).astype(np.float64)
    ijk += np.array(data.GetExtent()[::2])[:, None]
    local = np.linalg.inv(source) @ affine
    coords = local[:3, :3] @ ijk + local[:3, 3:4]
    pix = np.rint(coords).astype(np.int64)
    residue = float(np.max(abs(coords - pix)))
    flat = np.ravel_multi_index(tuple(pix[::-1]), shape)
    flat.sort()
    center = affine[:3, :3] @ ijk.mean(axis=1) + affine[:3, 3]
    model = vtk.vtkPolyData()
    node.GetClosedSurfaceRepresentation(sid, model)
    display = node.GetDisplayNode()
    ref = node.GetNodeReference("referenceImageGeometryRef")
    return dict(
        voxels=int(flat.size),
        hash=hashlib.sha256(flat.tobytes()).hexdigest(),
        centroid_mm=center.tolist(),
        grid_error_vox=residue,
        segments=[segment.GetName()],
        color=list(segment.GetColor()),
        cells=model.GetNumberOfCells(),
        display=[display.GetOpacity3D(), display.GetOpacity2DFill(), display.GetVisibility3D()],
        reference=ref.GetName() if ref else None,
        reference_id=node.GetNodeReferenceID("referenceImageGeometryRef"),
        _flat=flat,
    )


def read():
    settle()
    items = case_scene.catalog()["items"]
    nodes = {n["name"]: scene.GetNodeByID(n["id"]) for n in items}
    if len(nodes) != len(items):
        raise AssertionError("Duplicate names after restore")
    report = {}
    for name, node in nodes.items():
        info = dict(cls=node.GetClassName())
        if name == TX:
            info["matrix"] = matrix(node.GetMatrixTransformToWorld).tolist()
        else:
            p = node.GetParentTransformNode()
            info["parent"] = p.GetName() if p else None
        if name == CT:
            values = slicer.util.arrayFromVolume(node)
            display = node.GetDisplayNode()
            info.update(
                shape=list(values.shape),
                dtype=str(values.dtype),
                hash=hashlib.sha256(values.tobytes()).hexdigest(),
                ijk_ras=matrix(node.GetIJKToRASMatrix).tolist(),
                display=[display.GetWindow(), display.GetLevel()],
                _values=values.copy(),
            )
        elif name in (HEM, SKULL):
            info.update(segmentation(node, world))
        elif name == SKIN:
            mesh = node.GetMesh()
            info.update(
                cells=mesh.GetNumberOfCells(),
                points=mesh.GetNumberOfPoints(),
                display=[node.GetDisplayNode().GetOpacity(), node.GetDisplayNode().GetVisibility()],
                _xyz=vtk_to_numpy(mesh.GetPoints().GetData()).astype(float).copy(),
                _tri=vtk_to_numpy(mesh.GetPolys().GetConnectivityArray()).copy(),
                _offsets=vtk_to_numpy(mesh.GetPolys().GetOffsetsArray()).copy(),
            )
        elif name == MARK:
            info.update(
                points=slicer.util.arrayFromMarkupsControlPoints(node, world=True).tolist(),
                display=[node.GetDisplayNode().GetVisibility()],
            )
        report[name] = info
    return report


def simple(data):
    return {name: {k: v for k, v in props.items() if not k.startswith("_")} for name, props in data.items()}


def compare(now, version):
    expected = ALL if version == 1 else PART
    result = dict(
        expected=expected,
        actual=list(now),
        missing=sorted(set(expected) - set(now)),
        extra=sorted(set(now) - set(expected)),
        checks={},
        metrics={},
    )
    checks = result["checks"]
    checks["contents"] = not result["missing"] and not result["extra"]
    checks["volumes"] = scene.GetNumberOfNodesByClass("vtkMRMLScalarVolumeNode") == int(version == 1)
    for name in expected:
        if name not in now:
            continue
        a, b = base[name], now[name]
        checks[name + ".type_parent"] = (a["cls"], a.get("parent")) == (b["cls"], b.get("parent"))
        if "display" in a:
            checks[name + ".display"] = bool(np.allclose(a["display"], b["display"], rtol=0, atol=1e-6))
        if name == TX:
            err = float(np.max(np.abs(np.subtract(a["matrix"], b["matrix"]))))
            result["metrics"]["transform_delta"] = err
            checks["transform"] = err < 1e-6
        elif name == CT:
            checks["ct_grid"] = (
                a["shape"] == b["shape"]
                and a["dtype"] == b["dtype"]
                and bool(np.allclose(a["ijk_ras"], b["ijk_ras"], rtol=0, atol=1e-5))
            )
            checks["ct_pixels"] = a["hash"] == b["hash"]
            result["metrics"]["ct_mismatched_voxels"] = int(np.count_nonzero(a["_values"] != b["_values"]))
            checks["active_ct"] = all(
                n.GetBackgroundVolumeID() == scene.GetFirstNodeByName(CT).GetID()
                for n in slicer.util.getNodesByClass("vtkMRMLSliceCompositeNode")
            )
        elif name in (SKULL, HEM):
            delta = float(np.linalg.norm(np.subtract(a["centroid_mm"], b["centroid_mm"])))
            diff = int(np.setxor1d(a["_flat"], b["_flat"], assume_unique=True).size)
            result["metrics"][name] = dict(
                voxels=b["voxels"], mesh_cells=b["cells"], mismatched_voxels=diff, centroid_delta_mm=delta
            )
            checks[name + ".mask"] = a["hash"] == b["hash"] and b["grid_error_vox"] < 1e-4
            checks[name + ".position"] = delta < 1e-4
            checks[name + ".reference"] = b["reference"] == CT if version == 1 else not b["reference_id"]
            checks[name + ".segments"] = a["segments"] == b["segments"] and bool(
                np.allclose(a["color"], b["color"], atol=0.00001)
            )
            checks[name + ".surface"] = a["cells"] == b["cells"] and b["cells"] > 0
        elif name == SKIN:
            checks["surface_topology"] = (
                a["cells"] == b["cells"]
                and np.array_equal(a["_tri"], b["_tri"])
                and np.array_equal(a["_offsets"], b["_offsets"])
            )
            checks["surface_points"] = a["points"] == b["points"] and bool(
                np.allclose(a["_xyz"], b["_xyz"], rtol=0, atol=1e-4)
            )
        elif name == MARK:
            checks["landmarks"] = bool(np.allclose(a["points"], b["points"], rtol=0, atol=1e-5))
    result["failed"] = [k for k, v in checks.items() if not v]
    result["pass"] = not result["failed"]
    return result


def archived():
    records = []
    for row in store.history():
        rec = store.get(row["revision"])
        folder = store.verify(rec)
        with zipfile.ZipFile(folder / "scene.mrb") as z:
            files = [p for p in z.namelist() if "/Data/" in p and not p.endswith("/")]
            assert not z.testzip()
        records.append(
            dict(
                title=rec["title"],
                case_id=rec["case_id"],
                version=rec["version"],
                kind=rec["kind"],
                revision=rec["revision"],
                manifest=[r["name"] for r in rec["items"]],
                files=list(rec["files"]),
                data_files=files,
                bytes=(folder / "scene.mrb").stat().st_size,
            )
        )
    return records


def record(label, value):
    tmp = RUN / (label + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.rename(RUN / (label + ".json"))


def process(label):
    if label.startswith("clear"):
        assert slicer.app.testingEnabled() and (RUN / "ready.json").exists()
        scene.Clear(0)
        settle()
        rest = case_scene.catalog()["items"]
        assert not rest and not scene.GetNumberOfNodesByClass("vtkMRMLSegmentationNode")
        record(label, dict(remaining=len(rest)))
    else:
        state = read()
        if label.startswith("loaded"):
            version = int(label[-1])
            report = compare(state, version)
        else:
            report = compare(state, 1)
        if label.startswith("loaded") or label == "ready":
            slicer.util.mainWindow().centralWidget().grab().save(str(RUN / (label + ".png")))
        record(label, dict(scene=simple(state), result=report, history=archived()))


def serve():
    server = SceneServerController(port=int(os.environ["CASE_TEST_PORT"]))
    server.start(auth_token=os.environ.pop("CASE_TEST_TOKEN"))
    loop = qt.QEventLoop()
    timer = qt.QTimer()

    def tick():
        cmd = RUN / "command"
        if not cmd.is_file():
            return
        name = cmd.read_text().strip()
        cmd.unlink()
        timer.stop()
        try:
            if name == "exit":
                loop.quit()
                return
            assert name in ("saved1", "saved2", "clear1", "clear2", "loaded1", "loaded2")
            process(name)
        except Exception:
            traceback.print_exc()
            record(name, dict(error="Native verification failed"))
        finally:
            timer.start(120)

    timer.connect("timeout()", tick)
    timer.start(120)
    qt.QTimer.singleShot(900000, loop.quit)
    process("ready")
    print("READY", flush=True)
    loop.exec_()
    timer.stop()
    server.stop()


if __name__ == "__main__":
    try:
        setup()
        source_node = scene.GetFirstNodeByName(CT)
        shape = slicer.util.arrayFromVolume(source_node).shape
        world = world_matrix(source_node) @ matrix(source_node.GetIJKToRASMatrix)
        del source_node
        base = read()
        assert set(base) == set(ALL), list(base)
        serve()
        slicer.util.exit(0)
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
