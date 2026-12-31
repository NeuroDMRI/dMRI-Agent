import os, sys, traceback, json
from pathlib import Path
import slicer, vtk, numpy as np
from vtk.util.numpy_support import vtk_to_numpy

sys.path.insert(0, str(Path(__file__).parent))
import case_live_scene as probe
from case_live_scene import CT, SKULL, HEM, TX, ALL, PART, scene, settle, read


def check():
    assert slicer.app.testingEnabled() and not probe.case_scene.catalog()["items"]
    version = int(os.environ["CHECK_VERSION"])
    path = Path(os.environ["CASE_TEST_RUN"])
    ready = json.loads((path / "ready.json").read_text())["scene"]
    probe.world = np.asarray(ready[TX]["matrix"]) @ np.asarray(ready[CT]["ijk_ras"])
    probe.shape = tuple(ready[CT]["shape"])
    source = path / ("V" + str(version) + ".mrb")
    print("Begin standalone", version, flush=True)
    assert slicer.util.loadScene(str(source), {"clear": False}) is not False
    settle()
    restored = read()
    assert set(restored) == set(ALL if version == 1 else PART)
    hierarchy = scene.GetSubjectHierarchyNode()
    report = dict(version=version, items=list(restored), segments={})
    for name in (HEM, SKULL):
        node = scene.GetFirstNodeByName(name)
        rec = restored[name]
        assert rec["hash"] == ready[name]["hash"] and rec["cells"] == ready[name]["cells"]
        assert np.linalg.norm(np.subtract(rec["centroid_mm"], ready[name]["centroid_mm"])) < 1e-4
        item = hierarchy.GetItemByDataNode(node)
        children = vtk.vtkIdList()
        hierarchy.GetItemChildren(item, children)
        print("hierarchy", name, item, children.GetNumberOfIds(), flush=True)
        assert item and children.GetNumberOfIds() == 1
        assert rec["reference"] == (CT if version == 1 else None)
        report["segments"][name] = dict(
            children=children.GetNumberOfIds(), mask_match=True, mesh_cells=rec["cells"]
        )
    # Edit only unsaved in-memory copies. Both versions must support editing without
    # loading an additional volume, even if no reference CT was requested.
    for name in (SKULL, HEM):
        node = scene.GetFirstNodeByName(name)
        sid = node.GetSegmentation().GetNthSegmentID(0)
        original = slicer.vtkOrientedImageData()
        assert node.GetBinaryLabelmapRepresentation(sid, original)
        edited = slicer.vtkOrientedImageData()
        edited.DeepCopy(original)
        vox = vtk_to_numpy(edited.GetPointData().GetScalars())
        nz = np.flatnonzero(vox)
        vox[nz[len(nz) // 2]] = 0
        edited.Modified()
        logic = slicer.vtkSlicerSegmentationsModuleLogic
        assert logic.SetBinaryLabelmapToSegment(edited, node, sid, logic.MODE_REPLACE)
        reduced = probe.segmentation(node, probe.world)
        assert reduced["voxels"] == ready[name]["voxels"] - 1
        assert logic.SetBinaryLabelmapToSegment(original, node, sid, logic.MODE_REPLACE)
        restored_mask = probe.segmentation(node, probe.world)
        assert restored_mask["hash"] == ready[name]["hash"]
        report["segments"][name]["edit_and_restore"] = True
        print("PASS editable and restored", name, flush=True)
    print("Begin clear", flush=True)
    scene.Clear(0)
    settle()
    print("End clear", flush=True)
    (path / f"fresh{version}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))


try:
    check()
    slicer.util.exit(0)
except Exception:
    traceback.print_exc()
    slicer.util.exit(1)
