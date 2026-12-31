"""Smoke test against stock 3D Slicer --testing using a new synthetic scene."""

from pathlib import Path
import re
import traceback

import numpy as np
import slicer


def check():
    if not slicer.app.testingEnabled() or slicer.mrmlScene.GetNumberOfNodesByClass(
        "vtkMRMLVolumeNode"
    ):
        raise RuntimeError("Start an empty, isolated Slicer with --testing")
    root = Path(__file__).resolve().parents[1] / "protocols" / "SLICER_MANUAL"
    index = (root / "PROTOCOL.md").read_text(encoding="utf-8")
    ids = re.findall(r"^- \[(\w+)\]\(code_templates/modules/\1\.md\)", index, re.M)
    assert len(ids) == len(set(ids)) == 39
    manager = slicer.app.moduleManager()
    cli_count, fields = 0, 0
    documents = {}
    for name in ids:
        module = manager.module(name)
        assert module and module.isBuiltIn, name
        doc = (root / "code_templates" / "modules" / f"{name}.md").read_text(
            encoding="utf-8"
        )
        documents[name] = doc
        assert doc.splitlines()[0].endswith(" · " + module.title), (name, module.title)
        params = re.search(r"常用字段有 (.+?)。", doc)
        if not params:
            continue
        cli_count += 1
        cli = slicer.cli.createNode(module)
        try:
            available = {
                cli.GetParameterName(group, index)
                for group in range(cli.GetNumberOfParameterGroups())
                for index in range(cli.GetNumberOfParametersInGroup(group))
            }
            names = re.findall(r"`(\w+)`", params[1])
            assert names and set(names) <= available, (name, set(names) - available)
            fields += len(names)
        finally:
            if cli.GetScene():
                slicer.mrmlScene.RemoveNode(cli)
    assert cli_count == 14
    data = np.arange(4096, dtype=np.int16).reshape(16, 16, 16)
    volume = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "Synthetic")
    slicer.util.updateVolumeFromArray(volume, data.copy())
    volume.CreateDefaultDisplayNodes()
    slicer.util.setSliceViewerLayers(background=volume, fit=True)
    slicer.util.selectModule("SegmentEditor")
    slicer.app.processEvents()
    editor = slicer.modules.segmenteditor.widgetRepresentation().self().editor
    editor.setSourceVolumeNode(volume)
    seg = editor.segmentationNode()
    editor.setCurrentSegmentID(seg.GetSegmentation().AddEmptySegment("", "Test"))
    slicer.app.processEvents()
    sections = re.findall(r"^## (.+?) · ", documents["SegmentEditor"], re.M)
    names = [name for name in sections if name != "Controls"]
    assert len(names) == 14 and set(names) <= set(editor.availableEffectNames())
    buttons = [
        button
        for button in slicer.util.findChildren(widget=editor, className="QToolButton")
        if button.visible and button.objectName in ["NULL", *names]
    ]
    order = [b.objectName for b in sorted(buttons, key=lambda b: (b.y, b.x))]
    assert order == ["NULL", *names], order
    for name in names:
        editor.setActiveEffectByName(name)
        slicer.app.processEvents()
        assert editor.activeEffect().name == name, name
    editor.setActiveEffectByName("")
    assert np.array_equal(slicer.util.arrayFromVolume(volume), data)
    print(
        f"PASS Slicer {slicer.app.applicationVersion}: {len(ids)} built-ins, {fields} CLI fields "
        f"in {cli_count} modules, {len(names)} effect buttons and names",
        flush=True,
    )


if __name__ == "__main__":
    try:
        check()
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
    else:
        slicer.util.exit(0)
