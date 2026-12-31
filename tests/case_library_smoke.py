"""Run with .venv/bin/python tests/case_library_smoke.py, using an isolated Slicer."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def launch():
    sys.path.insert(0, str(ROOT))
    from scripts.slicer_preview import preview

    with tempfile.TemporaryDirectory() as temp:
        command, env = preview(Path(temp))
        env.update(SLICER_AGENT_CASES_DIR=str(Path(temp) / "cases"), SLICER_AGENT_LIBRARY_PROBE="1")
        done = subprocess.run(
            command + ["--testing", "--no-splash", "--python-script", str(Path(__file__).resolve())],
            env=env,
            timeout=150,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        print(done.stdout.decode("utf-8", "replace"), flush=True)
        done.check_returncode()


def run():
    import numpy as np
    import qt
    import slicer
    import vtk

    sys.path.insert(0, str(ROOT / "slicer_extension/DMRIAgentSlicer"))
    from DMRIAgentLib.case_panel import CasesWindow
    from DMRIAgentLib import case_scene

    def shot(widget, name):
        for _ in range(5):
            slicer.app.processEvents()
        if os.environ.get("CASE_PROBE_SHOTS"):
            widget.grab().save(str(Path(os.environ["CASE_PROBE_SHOTS"]) / (name + ".png")))

    scene = slicer.mrmlScene
    store = case_scene.library()
    assert not store.root.exists() and not scene.GetNumberOfNodesByClass("vtkMRMLVolumeNode")
    t = scene.AddNewNodeByClass("vtkMRMLLinearTransformNode", "T_01")
    matrix = vtk.vtkMatrix4x4()
    matrix.SetElement(0, 3, 32.5)
    t.SetMatrixTransformToParent(matrix)
    vol = scene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "003")
    z, y, x = np.ogrid[-24:25, -90:90, -74:74]
    d = (z / 23) ** 2 + (y / 82) ** 2 + (x / 69) ** 2
    small = (z / 9) ** 2 + ((y - 12) / 24) ** 2 + ((x - 18) / 19) ** 2
    pixels = ((d < 1) * 1200 - (d < 0.86) * 1100 + (small < 1) * 250).astype(np.int16)
    slicer.util.updateVolumeFromArray(vol, pixels.copy())
    vol.SetSpacing(0.75, 0.75, 2.5)
    vol.CreateDefaultDisplayNodes()
    vol.GetDisplayNode().AutoWindowLevelOff()
    vol.GetDisplayNode().SetWindowLevel(460.0, 175.0)
    original_path = store.root.parent / "source.nrrd"
    assert slicer.util.saveNode(vol, str(original_path), {})
    vol.SetAndObserveTransformNodeID(t.GetID())
    seg = scene.AddNewNodeByClass("vtkMRMLSegmentationNode", "Segmentation_2")
    seg.CreateDefaultDisplayNodes()
    seg.SetAndObserveTransformNodeID(t.GetID())
    seg.SetReferenceImageGeometryParameterFromVolumeNode(vol)
    regions = [("外层", (d < 1) & (d > 0.86)), ("内部区域", small < 1)]
    for i, (label, mask) in enumerate(regions):
        seg.GetSegmentation().AddEmptySegment(str(i), label)
        seg.GetSegmentation().GetNthSegment(i).SetColor(*[(0.91, 0.75, 0.43), (0.85, 0.42, 0.48)][i])
        slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype("uint8"), seg, str(i), vol)
    seg.GetDisplayNode().SetOpacity(0.63)
    seg.CreateClosedSurfaceRepresentation()
    marks = scene.AddNewNodeByClass("vtkMRMLMarkupsLineNode", "L_1")
    marks.SetAndObserveTransformNodeID(t.GetID())
    marks.AddControlPoint(57.0, 76.5, 60.0)
    marks.AddControlPoint(81.0, 76.5, 60.0)
    poly = vtk.vtkSphereSource()
    poly.SetThetaResolution(42)
    poly.SetPhiResolution(50)
    poly.Update()
    model = scene.AddNewNodeByClass("vtkMRMLModelNode", "47")
    model.SetAndObservePolyData(poly.GetOutput())
    model.CreateDefaultDisplayNodes()
    model.GetDisplayNode().SetOpacity(0.38)
    table = scene.AddNewNodeByClass("vtkMRMLTableNode", "Table_1")
    table.AddColumn().SetName("Volume (mL)")
    table.AddEmptyRow()
    table.SetCellText(0, 0, f"{regions[1][1].sum() * np.prod(vol.GetSpacing()) / 1000:.2f}")

    def storage():
        return [
            (
                n.GetID(),
                n.GetStorageNodeID(),
                n.GetStorageNode().GetFileName() if n.GetStorageNode() else None,
            )
            for n in (vol, seg, t, model, marks, table)
        ]

    sources = storage()
    assert not seg.GetStorageNode()
    source_url, root = scene.GetURL(), scene.GetRootDirectory()
    original_nodes = [t, vol, seg, marks, model, table]
    slicer.util.selectModule("DMRIAgentSlicer")
    panel = slicer.modules.dmriagentslicer.widgetRepresentation().self()
    panel._response_language = "zh-CN"
    panel._translate_controls()
    fold = panel.cases_panel.widget
    assert fold.collapsed and panel.cases_panel.window is None
    shot(panel.parent, "cases-closed")
    assert not store.root.exists()

    def open_window():
        assert fold.collapsed
        fold.click()
        slicer.app.processEvents()
        win = panel.cases_panel.window
        assert isinstance(win, CasesWindow) and win.dialog.isVisible()
        return win

    first = open_window()
    first.tabs.currentIndex = 1
    blank = first.pages[1]
    assert not blank.record and not blank.apply.enabled and not store.root.exists()
    first.dialog.reject()
    assert fold.collapsed and panel.cases_panel.window is None
    window = open_window()
    dialog = window.pages[0]
    assert len(dialog.items) == 6, dialog.items
    assert not dialog.apply.enabled
    dialog.title.text = "DEMO-07"
    dialog.note.text = "合成头模 · 保存测试"
    assert dialog.full.checked and dialog.all.isHidden() and dialog.apply.enabled
    dialog.parts.click()
    assert not dialog.apply.enabled
    dialog.all.click()

    def check(node, state):
        j = next(i for i, r in enumerate(dialog.items) if r["id"] == node.GetID())
        dialog.rows[j].setCheckState(0, qt.Qt.Checked if state else qt.Qt.Unchecked)

    check(t, False)
    check(model, False)
    check(vol, False)
    assert "003" in dialog.hint.text and "T_01" in dialog.hint.text
    check(vol, True)
    dialog.full.click()
    dialog.parts.click()
    window.tabs.currentIndex = 1
    window.tabs.currentIndex = 0
    assert dialog.title.text == "DEMO-07" and len(dialog.ids) == 4
    index = next(i for i, r in enumerate(dialog.items) if r["id"] == seg.GetID())
    dialog.tree.setCurrentItem(dialog.rows[index])
    dialog._alias("修订后的分割")
    dialog.alias.text = "修订后的分割"
    assert not dialog.image.isHidden() and dialog.active["kind"] == "seg"
    shot(dialog.dialog, "cases-save")
    assert storage() == sources, storage()
    assert dialog.apply.enabled
    dialog.apply.click()
    assert not dialog.problem.text, dialog.problem.text
    latest = store.history()[0]
    record = store.get(latest["revision"])
    assert len(record["items"]) == 5 and record["version"] == 1
    assert record["kind"] == "selection" and list(record["files"]) == ["scene.mrb"]
    folder = store.verify(record)
    assert [p.name for p in folder.iterdir()] == ["scene.mrb"]
    with zipfile.ZipFile(folder / "scene.mrb") as bundle:
        text = bundle.read("scene/scene.mrml")
        assert model.GetID().encode() not in text
        assert not any(n.endswith("47.vtk") for n in bundle.namelist())
        assert original_path.name.encode() not in text
    assert storage() == sources, storage()
    assert vol.GetStorageNode().GetFileName() == str(original_path)
    assert seg.GetName() == "Segmentation_2"
    print("PASS deferred startup, selected save and original source paths", flush=True)

    old = case_scene.catalog()
    model.SetName("48")
    try:
        case_scene.save(scene=old["scene"], kind="items", ids=[model.GetID()], title="stale")
    except ValueError as e:
        assert "changed" in str(e)
    else:
        raise AssertionError("Stale selection accepted")
    model.SetName("47")
    dialog = open_window().pages[0]
    dialog.target.currentIndex = 1
    assert dialog.full.checked
    dialog.dialog.show()
    shot(dialog.dialog, "cases-mrb")
    assert dialog.full.checked and dialog.apply.enabled
    dialog.apply.click()
    assert not dialog.problem.text, dialog.problem.text
    later = store.history()[0]
    assert list(store.get(later["revision"])["files"]) == ["scene.mrb"]
    assert later["case_id"] == record["case_id"] and later["version"] == 2 and later["kind"] == "scene"
    assert storage() == sources, storage()
    assert vol.GetStorageNode().GetFileName() == str(original_path)
    assert (scene.GetURL(), scene.GetRootDirectory()) == (source_url, root)
    print("PASS stale selection rejected, MRB appended, original state preserved", flush=True)

    window = open_window()
    window.tabs.currentIndex = 1
    hist = window.pages[1]
    hist.query.text = "absent"
    assert not hist.records and not hist.apply.enabled
    hist.query.text = "demo"
    assert len(hist.records) == 2
    hist.target.currentIndex = 1
    hist.dialog.show()
    assert hist.record["revision"] == latest["revision"]
    hist.note.text = "复核完毕"
    hist.edit.click()
    assert store.get(latest["revision"])["note"] == "复核完毕"
    idx = next(i for i, r in enumerate(hist.items) if r["id"] == seg.GetID())
    hist.tree.setCurrentItem(hist.rows[idx])
    assert hist.alias.text == "修订后的分割" and not hist.image.isHidden()
    assert not (hist.rows[idx].flags() & qt.Qt.ItemIsUserCheckable)
    assert hist.apply.text == "加载病例" and hist.export.visible and hist.all.isHidden()
    portable = store.root.parent / "portable.mrb"
    hist._export_path = lambda name: str(portable.with_suffix(""))
    hist.export.click()
    assert not hist.problem.text, hist.problem.text
    assert portable.read_bytes() == (folder / "scene.mrb").read_bytes()
    shot(hist.dialog, "cases-history")
    hist.apply.click()
    assert not hist.problem.text, hist.problem.text
    copies = slicer.util.getNodesByClass("vtkMRMLSegmentationNode")
    assert len(copies) == 2
    added = copies[-1]
    assert not added.GetStorageNode()
    assert added.GetParentTransformNode() != t
    restored = vtk.vtkMatrix4x4()
    added.GetParentTransformNode().GetMatrixTransformToParent(restored)
    assert restored.GetElement(0, 3) == 32.5
    print("PASS history edit, display labels, whole revision load and parent transform", flush=True)
    assert len(slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")) == 2
    assert all(
        n.GetBackgroundVolumeID() == added.GetNodeReferenceID("referenceImageGeometryRef")
        for n in slicer.util.getNodesByClass("vtkMRMLSliceCompositeNode")
    )
    assert len(slicer.util.getNodesByClass("vtkMRMLMarkupsLineNode")) == 2
    assert len(slicer.util.getNodesByClass("vtkMRMLTableNode")) == 2
    assert [n for n in slicer.util.getNodesByClass("vtkMRMLModelNode") if n.GetName() == "47"] == [model]
    loaded = case_scene.load(latest["revision"])["loaded"]
    assert len(loaded) == 5
    by_class = {scene.GetNodeByID(r["id"]).GetClassName(): scene.GetNodeByID(r["id"]) for r in loaded}
    cp = by_class[vol.GetClassName()]
    np.testing.assert_array_equal(pixels, slicer.util.arrayFromVolume(cp))
    sg = by_class[seg.GetClassName()]
    assert sg.GetNodeReferenceID("referenceImageGeometryRef") == cp.GetID()
    for i, (_, mask) in enumerate(regions):
        np.testing.assert_array_equal(mask, slicer.util.arrayFromSegmentBinaryLabelmap(sg, str(i), cp))
    np.testing.assert_allclose(cp.GetSpacing(), vol.GetSpacing(), rtol=0, atol=1e-8)
    np.testing.assert_allclose(cp.GetOrigin(), vol.GetOrigin(), rtol=0, atol=1e-8)
    assert not cp.GetStorageNode()
    assert any(r["id"] == cp.GetID() for r in case_scene.catalog()["items"])
    assert not cp.GetStorageNode()
    copies = case_scene.load(later["revision"])["loaded"]
    assert len(copies) >= 6
    restored_model = next(scene.GetNodeByID(r["id"]) for r in copies if r["name"] == "47")
    assert restored_model.GetMesh().GetNumberOfCells() == model.GetMesh().GetNumberOfCells()
    assert abs(restored_model.GetDisplayNode().GetOpacity() - 0.38) < 1e-6
    assert all(n.GetScene() and scene.GetNodeByID(n.GetID()) == n for n in original_nodes)
    assert (scene.GetURL(), scene.GetRootDirectory()) == (source_url, root)
    np.testing.assert_array_equal(pixels, slicer.util.arrayFromVolume(vol))
    assert vol.GetStorageNode().GetFileName() == str(original_path)
    solo = case_scene.save(scene=case_scene.catalog()["scene"], ids=[seg.GetID()], title="seg only")
    assert [r["kind"] for r in solo["items"]] == ["transform", "seg"]
    with zipfile.ZipFile(store.verify(solo) / "scene.mrb") as bundle:
        assert vol.GetID().encode() not in bundle.read("scene/scene.mrml")
        assert not any(n.endswith("003.nrrd") for n in bundle.namelist())
    assert seg.GetNodeReferenceID("referenceImageGeometryRef") == vol.GetID()
    alone = case_scene.load(solo["revision"])["loaded"]
    assert len(alone) == 2
    solo_seg = next(scene.GetNodeByID(r["id"]) for r in alone if r["name"] == seg.GetName())
    assert solo_seg.GetNodeReferenceID("referenceImageGeometryRef") is None
    n = scene.GetNumberOfNodes()
    directory = store.verify(record)
    (directory / "scene.mrb").write_bytes(b"broken")
    try:
        case_scene.load(latest["revision"])
    except ValueError:
        assert scene.GetNumberOfNodes() == n
    else:
        raise AssertionError("Corrupt payload loaded")
    print("PASS full load, matching voxels, no excluded CT references, tamper rejection", flush=True)

    # Only in this isolated --testing instance. Remove access to the source and library.
    scene.Clear(0)
    original_path.rename(original_path.with_suffix(".unavailable"))
    store.root.rename(store.root.with_name("offline"))
    assert slicer.util.loadScene(str(portable), {"clear": True}) is not False
    (ct,) = slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
    (lesion,) = slicer.util.getNodesByClass("vtkMRMLSegmentationNode")
    np.testing.assert_array_equal(pixels, slicer.util.arrayFromVolume(ct))
    assert lesion.GetNodeReferenceID("referenceImageGeometryRef") == ct.GetID()
    layers = slicer.util.getNodesByClass("vtkMRMLSliceCompositeNode")
    assert layers and all(n.GetBackgroundVolumeID() == ct.GetID() for n in layers)
    assert ct.GetDisplayNode().GetColorNodeID() == "vtkMRMLColorTableNodeGrey"
    assert ct.GetDisplayNode().GetWindow() == 460 and ct.GetDisplayNode().GetLevel() == 175
    assert abs(lesion.GetDisplayNode().GetOpacity() - 0.63) < 1e-6
    assert ct.GetParentTransformNode() == lesion.GetParentTransformNode()
    ct.GetParentTransformNode().GetMatrixTransformToParent(restored)
    assert restored.GetElement(0, 3) == 32.5
    for i, (_, mask) in enumerate(regions):
        np.testing.assert_array_equal(mask, slicer.util.arrayFromSegmentBinaryLabelmap(lesion, str(i), ct))
    (line,) = slicer.util.getNodesByClass("vtkMRMLMarkupsLineNode")
    assert (
        line.GetNumberOfControlPoints() == 2 and line.GetParentTransformNode() == ct.GetParentTransformNode()
    )
    values = slicer.util.arrayFromMarkupsControlPoints(line, world=True)
    np.testing.assert_allclose(values, [[89.5, 76.5, 60.0], [113.5, 76.5, 60.0]])
    camera = slicer.util.getNodesByClass("vtkMRMLCameraNode")[0].GetCamera()
    np.testing.assert_allclose(camera.GetFocalPoint(), [87.625, 67.125, 60.0], atol=1.5)
    (tab,) = slicer.util.getNodesByClass("vtkMRMLTableNode")
    assert tab.GetTable().GetColumnName(0) == "Volume (mL)"
    assert not any(n.GetName() == "47" for n in slicer.util.getNodesByClass("vtkMRMLModelNode"))
    if os.environ.get("CASE_PROBE_SHOTS"):
        (Path(os.environ["CASE_PROBE_SHOTS"]) / "DEMO-07-v1.mrb").write_bytes(portable.read_bytes())
    print(
        "PASS standalone MRB restores the selected scene with original data and library offline", flush=True
    )


if __name__ == "__main__":
    if os.getenv("SLICER_AGENT_LIBRARY_PROBE") == "1":
        import slicer

        try:
            run()
        except Exception:
            traceback.print_exc()
            slicer.util.exit(1)
        else:
            slicer.util.exit(0)
    else:
        launch()
