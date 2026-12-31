"""Isolated Slicer --testing probe for a phantom or the pinned public CT-MR Brain sample."""

import base64
import json
import os
from pathlib import Path
import sys
import traceback

import numpy as np
import qt
import slicer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "slicer_extension" / "DMRIAgentSlicer"))
sys.path.insert(0, str(ROOT))
from scripts.slicer_preview_scene import load_public_ct
from DMRIAgentLib.computer_use import SlicerComputer, polygon, Refused
from DMRIAgentLib.scene_server import SceneServerController


def settle():
    slicer.app.processEvents()
    slicer.util.forceRenderAllViews()
    slicer.app.processEvents()


def setup():
    scene = slicer.mrmlScene
    assert not scene.GetNumberOfNodesByClass("vtkMRMLVolumeNode")
    assert not scene.GetNumberOfNodesByClass("vtkMRMLSegmentationNode")
    if os.environ.get("SLICER_AGENT_SAMPLE") in ("CTBrain", "ICH-ADAPT2"):
        source = load_public_ct(os.environ["SLICER_AGENT_SAMPLE"])
        # Let Qt finish initial splitter/layout resize before sampling coordinates.
        ready = qt.QEventLoop()
        qt.QTimer.singleShot(800, ready.quit)
        ready.exec_()
        settle()
        return source, slicer.util.arrayFromVolume(source).copy()
    k, j, i = np.ogrid[:41, :121, :121]
    data = np.zeros((41, 121, 121), dtype=np.int16)
    data[((i - 60) / 47) ** 2 + ((j - 60) / 54) ** 2 + ((k - 20) / 18) ** 2 < 1] = 2
    data[((i - 78) / 19) ** 2 + ((j - 72) / 21) ** 2 + ((k - 20) / 12) ** 2 < 1] = 9
    data[(i - 30) ** 2 + (j - 40) ** 2 + (k - 20) ** 2 < 10**2] = 9
    source = scene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "Synthetic")
    slicer.util.updateVolumeFromArray(source, data.copy())
    source.SetOrigin(-60, -60, -40)
    source.SetSpacing(1, 1, 2)
    source.CreateDefaultDisplayNodes()
    source.GetDisplayNode().AutoWindowLevelOff()
    source.GetDisplayNode().SetWindowLevel(10, 5)
    lm = slicer.app.layoutManager()
    lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    slicer.util.setSliceViewerLayers(background=source, fit=True)
    for name in ("Red", "Yellow", "Green"):
        lm.sliceWidget(name).sliceLogic().SetSliceOffset(0.0)
    settle()
    return source, data


def check_growth(source, data):
    comp = SlicerComputer()
    scene = slicer.mrmlScene
    classes = ["vtkMRMLSegmentationNode", "vtkMRMLSegmentEditorNode"]
    counts = [scene.GetNumberOfNodesByClass(c) for c in classes]
    observation = comp._run(dict(action="observe", view="Red"))
    frame = observation["frame"]
    low, high = observation["source_bounds_xy"]
    assert 0 < low[0] < 500 < high[0] < 999
    assert len(comp._run(dict(action="observe", view="Red", frame=frame, points=[low, high]))["samples"]) == 2
    frame = comp.frame[0]
    args = dict(action="grow", stage="preview", frame=frame, radius_mm=1.5,
                foreground=[[[400, 360], [400, 440]]],
                background=[[[260, 330], [260, 500]], [[550, 325], [550, 480]],
                            [[360, 150], [460, 150]], [[350, 630], [450, 630]]])
    clash = comp.handle(json.dumps(dict(args, background=args["foreground"])).encode())
    assert "overlap" in clash["error"] and not comp.draft
    args["frame"] = comp._run(dict(action="observe", view="Red"))["frame"]
    local = comp._run(dict(args, scope="local_3d"))
    assert local["candidate_voxels"] > 1245
    assert comp._run(dict(action="grow", stage="discard", frame=local["frame"]))["discarded"]
    stale = comp.handle(json.dumps(dict(action="grow", stage="apply", frame=local["frame"])).encode())
    assert "STALE_FRAME" in stale["error"] and not comp.draft
    args["frame"] = comp._run(dict(action="observe", view="Red"))["frame"]
    # The phantom's larger, bright ellipse has a known central slice.
    first = comp._run(args)
    assert first["candidate_voxels"] > first["foreground_voxels"] and not first["committed"]
    assert not comp.draft and not comp.checkpoints
    assert counts == [scene.GetNumberOfNodesByClass(c) for c in classes]
    settle()
    second = comp._run(dict(action="grow", stage="refine", frame=first["frame"],
                            foreground=[[[415, 405]]]))
    assert not comp.draft
    result = comp._run(dict(action="grow", stage="apply", frame=second["frame"]))
    assert result["committed"] and result["verified"] and result["draft_voxels"] == second["candidate_voxels"]
    actual = comp._mask()
    assert actual.sum() == actual[20].sum()
    target = data[20] == 9
    target[:, :50] = False
    dice = 2 * (actual[20] & target).sum() / (actual.sum() + target.sum())
    print("Native Grow from seeds", first["foreground_voxels"], actual.sum(), "Dice", dice, flush=True)
    assert dice > 0.9
    comp.undo()
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    assert not comp._mask().any()
    scene.RemoveNode(comp.draft)
    settle()
    print("PASS native seed preview, extra strokes, apply and undo", flush=True)


def check_roi(source, data):
    # Non-convex, oblique ring on a volume with unequal axes. One value per column.
    mask = np.zeros((15, 30, 25), dtype=bool)
    ring = [(x, y, 2 + x / 5) for x, y in [(2, 2), (12, 2), (12, 6), (7, 6), (7, 12), (2, 12)]]
    assert polygon(mask, ring, True) == 70
    assert mask.sum(axis=0).max() == 1 and not mask[:, 8, 9].any()
    polygon(mask, ring[::-1], False)
    assert not mask.any()
    for bad in ([ring[i] for i in [0, 2, 1, 5]], [ring[0]] * 3):
        try:
            polygon(mask, bad, True)
        except Refused:
            continue
        raise AssertionError("Invalid ring accepted")

    computer = SlicerComputer()

    def call(action, **params):
        return computer.handle(json.dumps(dict(action=action, **params)).encode())

    def observe():
        settle()
        return call("observe", view="Red")["frame"]

    roi = dict(action="polygon", points=[[450, 450], [550, 450], [550, 550], [450, 550]])
    bad = dict(action="threshold", low=12, high=4)
    failed = call("batch", frame=observe(), steps=[roi, bad])
    assert not failed["ok"] and not computer.draft and not computer.checkpoints
    first = observe()
    result = call("batch", frame=first, steps=[roi], preview=True)
    assert result.get("verified") and result.get("png") and result["frame"] != first, str(result)[:130]
    assert not call("batch", frame=first, steps=[roi])["ok"]
    original = computer._mask()
    assert original[20].any() and original[20].sum() == original.sum()
    clear = dict(roi, action="erase_polygon")
    assert not call("batch", frame=observe(), steps=[clear, bad])["ok"]
    np.testing.assert_array_equal(computer._mask(), original)
    assert len(computer.checkpoints) == 1
    result = call("batch", frame=observe(), steps=[clear, dict(action="threshold", low=8, high=9),
                  dict(action="surface", opacity=0.7)], preview=True)
    assert result.get("surface", {}).get("visible") and result.get("verified"), str(result)[:300]
    np.testing.assert_array_equal(computer._mask(), data == 9)
    assert len(computer.checkpoints) == 2
    computer.undo()
    np.testing.assert_array_equal(computer._mask(), original)
    computer.undo()
    assert not computer._mask().any()
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    slicer.mrmlScene.RemoveNode(computer.draft)
    settle()
    print("PASS polygon, batch rollback, surface, single undo and readback", flush=True)


def check(source, data):
    import vtk

    comp = SlicerComputer()
    lm = slicer.app.layoutManager()

    def act(action, **args):
        out = comp._run(dict(action=action, **args))
        settle()
        if action != "observe":
            print(action, out, flush=True)
        return out

    def frame(view="Red"):
        return act("observe", view=view)["frame"]

    def refused(request):
        result = comp.handle(json.dumps(request).encode())
        assert not result["ok"], result
        print("Refused:", result["error"], flush=True)

    first = frame()
    lm.sliceWidget("Red").sliceLogic().SetSliceOffset(2.0)
    settle()
    refused(dict(action="threshold", low=8, high=9, frame=first))
    assert not comp.draft
    act("scroll", frame=frame(), steps=-1)
    act("window", frame=frame(), window=10, level=5)
    act("zoom", frame=frame(), factor=1.1)
    old = frame()
    act("threshold", frame=old, low=8, high=9)
    refused(dict(action="undo", frame=old))
    np.testing.assert_array_equal(comp._mask(), data == 9)
    red = lm.sliceWidget("Red")
    inv = vtk.vtkMatrix4x4()
    vtk.vtkMatrix4x4.Invert(red.mrmlSliceNode().GetXYToRAS(), inv)
    x, y, _, _ = inv.MultiplyPoint((18, 12, 0, 1))
    width, height = red.sliceView().renderWindow().GetSize()
    point = [round(1000 * x / width), round(1000 * (height - 1 - y) / height)]
    measured = act("observe", view="Red", frame=frame(), points=[point, [500, 500]])
    assert [p["raw"] for p in measured["samples"]] == [9, 2]
    refused(dict(action="observe", view="Yellow", frame=measured["frame"], points=[point]))
    act("keep_component", frame=frame(), start=point)
    assert comp._mask()[20, 72, 78] and not comp._mask()[20, 40, 30]
    keep = comp._mask()
    act("erase", frame=frame(), start=point, end=[500, 500], radius_mm=3.0)
    assert not comp._mask()[20, 72, 78]
    act("undo", frame=frame())
    np.testing.assert_array_equal(comp._mask(), keep)
    for view in ("Green", "Yellow", "Red"):
        act("paint", frame=frame(view), start=[500, 500], radius_mm=3)
        assert comp._mask()[20, 60, 60]
        comp.undo()
        settle()
        np.testing.assert_array_equal(comp._mask(), keep)
    act("surface", frame=frame(), opacity=0.55)
    act("orbit", frame=frame("3D"), degrees=15)
    act("layout", frame=frame("3D"), layout="axial")
    act("layout", frame=frame(), layout="four")
    act("undo", frame=frame())
    np.testing.assert_array_equal(comp._mask(), data == 9)
    act("undo", frame=frame())
    assert not comp._mask().any()
    act("paint", frame=frame(), start=[500, 500], radius_mm=4)
    # A manual edit must invalidate both a previous frame and undo ownership.
    manual = comp._mask()
    manual[20, 12, 15] = True
    slicer.util.updateSegmentBinaryLabelmapFromArray(
        manual.astype(np.uint8), comp.draft, comp.segment, source
    )
    settle()
    refused(dict(action="undo", frame=frame()))
    np.testing.assert_array_equal(comp._mask(), manual)
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    print("PASS: real Slicer views, isolation, edits and undo", flush=True)


def public_ct(source, data):
    import ScreenCapture

    computer = SlicerComputer()

    def run(action, **args):
        result = computer._run(dict(action=action, **args))
        settle()
        if action == "observe":
            png = base64.b64decode(result.pop("png"))
            (ROOT / ".cache" / ("ct-" + args["view"] + ".png")).write_bytes(png)
        print(action, result, flush=True)
        return result

    def look(view="Red"):
        return run("observe", view=view)["frame"]

    run("threshold", frame=look(), low=350, high=4000)
    np.testing.assert_array_equal(computer._mask(), (data >= 350) & (data <= 4000))
    run("surface", frame=look(), opacity=0.85)
    slicer.util.resetThreeDViews()
    settle()
    run("orbit", frame=look("3D"), degrees=25)
    ScreenCapture.ScreenCaptureLogic().captureImageFromView(None, str(ROOT / ".cache" / "ct-preview.png"))
    run("undo", frame=look())
    assert not computer._mask().any()
    run("paint", frame=look(), start=[500, 500], radius_mm=3.0)
    assert computer._mask().any()
    run("undo", frame=look())
    assert not computer._mask().any()
    np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    look()
    print("PASS public CT, original unchanged", flush=True)


def approval_review_ui(panel):
    """Render review events, keep one activity per call, and preserve explicit pending choices."""
    from unittest.mock import patch

    combo = panel.approval_mode_combo
    assert [combo.itemData(index) for index in range(combo.count)] == ["auto", "manual", "never"]
    assert combo.itemData(combo.currentIndex) == "auto"

    def review(call_id, decision, reason):
        return {"callId": call_id, "name": "run_shell", "mode": "auto", "decision": decision,
                "risk": "medium", "reason": reason}

    allowed = review("review-allowed", "allow", "Read-only fixture command")
    panel.handle_event({"type": "tool_review", "value": allowed})
    assert allowed["reason"] in panel.approval_review_notice.text
    index = panel._tool_activity_by_call[allowed["callId"]]
    count = len(panel.transcript_entries)
    panel.handle_event({"type": "tool_call_start", "value": {"callId": allowed["callId"], "name": "run_shell", "args": {}}})
    panel.handle_event({"type": "tool_call_response", "value": {"callId": allowed["callId"], "name": "run_shell", "output": "fixture"}})
    assert len(panel.transcript_entries) == count
    assert panel._tool_activity_by_call[allowed["callId"]] == index
    assert allowed["reason"] in panel.transcript_entries[index]["text"]
    assert panel.transcript_entries[index]["summary"].startswith("Completed")
    assert panel.pending_approval is None

    for decision, status in (("deny", "Rejected"), ("error", "Failed")):
        rejected = review(f"review-{decision}", decision, f"Fixture {decision} reason")
        panel.handle_event({"type": "tool_review", "value": rejected})
        assert rejected["reason"] in panel.approval_review_notice.text
        assert panel.transcript_entries[panel._tool_activity_by_call[rejected["callId"]]]["summary"].startswith(status)
        assert panel.pending_approval is None

    asking = review("review-asking", "ask", "Needs a human decision")
    panel.handle_event({"type": "tool_call_request", "value": {"callId": asking["callId"], "name": "run_shell",
                        "args": {"command": "printf fixture"}, "review": asking}})
    assert asking["reason"] in panel.approval_review_label.text
    pending = dict(panel.pending_approval)
    with patch.object(panel.logic, "respond_to_approval") as submit:
        combo.setCurrentIndex(combo.findData("never"))
        combo.setCurrentIndex(combo.findData("auto"))
        assert panel.pending_approval == pending
        submit.assert_not_called()
        panel.approve_button.click()
        submit.assert_called_once_with(pending, True)
    assert panel.pending_approval is None
    panel._reset_chat()


def approval_mode_while_pending(panel):
    """The live local backend must not resolve an existing approval on mode change."""
    from unittest.mock import patch
    from DMRIAgentLib.service_client import ServiceError

    combo = panel.approval_mode_combo
    pending = dict(panel.pending_approval)
    with (patch.object(panel.logic, "respond_to_approval", wraps=panel.logic.respond_to_approval) as response,
          patch.object(panel.logic.client, "send_command", wraps=panel.logic.client.send_command) as command):
        for mode in ("auto", "never", "manual"):
            combo.setCurrentIndex(combo.findData(mode))
            # Let the local service process the command before inspecting the same card.
            pause = qt.QEventLoop()
            qt.QTimer.singleShot(200, pause.quit)
            pause.exec_()
            settle()
            assert panel.pending_approval == pending
            assert panel.logic.approval_mode == mode
        response.assert_not_called()
        assert [call.args[1] for call in command.call_args_list] == ["auto_review_on", "auto_approve_on", "auto_approve_off"]

    with (patch.object(panel.logic.client, "send_command", return_value={"ok": False}),
          patch.object(panel.logic.client, "send_message") as send):
        combo.setCurrentIndex(combo.findData("never"))
        assert panel.pending_approval == pending
        assert panel.logic.approval_mode is None
        assert panel._approval_mode_error and panel.approval_review_notice.text
        try:
            panel.logic.send_message("This fixture message must not be sent", approval_mode="never")
        except ServiceError:
            pass
        else:
            raise AssertionError("An unconfirmed approval mode allowed a new message")
        send.assert_not_called()
    combo.setCurrentIndex(combo.findData("manual"))
    assert panel.logic.approval_mode == "manual"
    assert not panel._approval_mode_error
    assert panel.pending_approval == pending


def check_panel_layout_and_paths(panel):
    import tempfile

    dock = slicer.util.findChild(slicer.util.mainWindow(), "PanelDockWidget")
    probe = slicer.util.findChildren(dock, name="DataProbeCollapsibleWidget")
    assert not probe or probe[0].isHidden()
    assert not hasattr(panel, "workspace_card") and not hasattr(panel, "help_card")
    bar = panel.model_controls_layout
    assert bar.indexOf(panel.approval_mode_combo) + 1 == bar.indexOf(panel.undo_draft_button)
    assert bar.indexOf(panel.undo_draft_button) + 1 == bar.indexOf(panel.settings_button)
    assert not panel.undo_draft_button.icon.isNull()
    assert not panel.undo_draft_button.text
    assert "choose a file from Files" not in panel.transcript.toPlainText()
    editor = panel.prompt_edit
    original = editor.toPlainText()
    workspace = panel.runtime_manager.config.workspace
    session = panel.logic.session
    count = slicer.mrmlScene.GetNumberOfNodes()

    def drop(target, paths):
        mime = qt.QMimeData()
        mime.setUrls([qt.QUrl.fromLocalFile(str(p)) for p in paths])
        for cls, point in [
            (qt.QDragEnterEvent, qt.QPoint(8, 8)),
            (qt.QDragMoveEvent, qt.QPoint(8, 8)),
            (qt.QDropEvent, qt.QPointF(8, 8)),
        ]:
            event = cls(point, qt.Qt.CopyAction, mime, qt.Qt.LeftButton, qt.Qt.NoModifier)
            qt.QApplication.sendEvent(target, event)
            assert event.isAccepted(), (cls, target, editor.toPlainText())

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "CT 头部 #1%.nii.gz"
        path.touch()
        directory = Path(folder) / "DICOM 中文"
        directory.mkdir()
        editor.setPlainText("检查🧠结果")
        cursor = editor.textCursor()
        cursor.setPosition(4)
        editor.setTextCursor(cursor)
        drop(editor.viewport(), [path])
        assert editor.toPlainText() == f'检查🧠 "{path}" 结果', editor.toPlainText()
        editor.undo()
        assert editor.toPlainText() == "检查🧠结果"
        editor.clear()
        drop(panel.transcript.viewport(), [path, directory])
        assert editor.toPlainText() == f'"{path}"\n"{directory}"', editor.toPlainText()
        editor.clear()
        drop(panel.chat_card, [directory])
        assert editor.toPlainText() == f'"{directory}"', editor.toPlainText()
        assert session is panel.logic.session and workspace == panel.runtime_manager.config.workspace
        assert slicer.mrmlScene.GetNumberOfNodes() == count
        editor.setPlainText(original)
    print("PASS: toolbar and local file/folder drops into the composer", flush=True)


def panel_test(source, data):
    import time
    from unittest.mock import patch

    dock = slicer.util.findChild(slicer.util.mainWindow(), "PanelDockWidget")
    probes = slicer.util.findChildren(dock, name="DataProbeCollapsibleWidget")
    if probes:
        probe = probes[0]
        original = probe.isHidden()
        for hidden in (True, False):
            probe.setHidden(hidden)
            slicer.util.selectModule("DMRIAgentSlicer")
            settle()
            assert probe.isHidden()
            slicer.util.selectModule("Volumes")
            settle()
            assert probe.isHidden() == hidden
        probe.setHidden(original)
    slicer.util.selectModule("DMRIAgentSlicer")
    panel = slicer.modules.dmriagentslicer.widgetRepresentation().self()

    def wait_for(condition, seconds=25):
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError(
                    (
                        panel.runtime_manager.snapshot().message,
                        panel._last_error_text,
                        panel._last_event_kind,
                        panel.activity_text_label.text,
                    )
                )
            pause = qt.QEventLoop()
            qt.QTimer.singleShot(50, pause.quit)
            pause.exec_()

    def send_text_probe(prompt, visual):
        first_entry = len(panel.transcript_entries)
        panel.prompt_edit.setPlainText(prompt)
        with patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")):
            panel.on_send_message()
            wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
        assert panel.pending_approval is None, "An ordinary text question prompted for sharing"
        assert any(entry.get("role") == "AGENT" and "Plain fixture answer." in entry.get("text", "")
                   for entry in panel.transcript_entries[first_entry:]), "The ordinary text reply did not complete"
        assert panel.logic.scene_server.computer_enabled == visual
        assert panel.logic.scene_server.hybrid_enabled == visual

    def send_with_share_consent(prompt, approved=True):
        panel.prompt_edit.setPlainText(prompt)
        with patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")):
            panel.on_send_message()
            wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
        assert panel.pending_approval and panel.pending_approval.get("name") == "share_slicer_views", panel.pending_approval
        assert panel.logic.scene_server.hybrid_enabled
        assert str(panel.llm_mode_combo.currentText) in panel.approval_summary_label.toPlainText()
        assert "本次会话" in panel.approve_button.text
        if approved:
            panel.approve_button.click()
        else:
            panel.reject_button.click()

    def stop_visual_session(server):
        panel._on_vision_selected(False)
        assert not server.computer_enabled and not server.hybrid_enabled
        assert not panel.logic.view_revocation_pending
        panel.on_stop_session()

    wait_for(lambda: getattr(panel, "_model_ready", False))
    check_panel_layout_and_paths(panel)
    approval_review_ui(panel)
    assert panel.on_start_session()
    assert panel.logic.approval_mode == "auto"
    panel.approval_mode_combo.setCurrentIndex(panel.approval_mode_combo.findData("manual"))
    assert panel.logic.approval_mode == "manual"
    panel._reset_chat()
    assert panel.approval_mode_combo.itemData(panel.approval_mode_combo.currentIndex) == "manual"
    panel.on_service_settings()
    panel.settings_language_combo.setCurrentIndex(panel.settings_language_combo.findData("zh-CN"))
    assert panel._response_language == "zh-CN"
    prefs = panel._preferences
    assert [button.text for button, _ in prefs.nav] == ["通用", "对话"]
    assert prefs.stack.count == 2
    prefs.nav[1][0].click()
    assert prefs.stack.currentIndex == 1 and panel.settings_vision_box.visible
    prefs.nav[0][0].click()
    assert prefs.stack.currentIndex == 0
    assert "Wei Zhang" in panel.settings_credits.text and "Fan’s Lab" in panel.settings_credits.text
    assert "撤销草稿" in panel.undo_draft_button.accessibleName
    assert [panel.approval_mode_combo.itemText(index) for index in range(panel.approval_mode_combo.count)] == [
        "自动审批", "逐次审批", "无需审批",
    ]
    panel._settings_dialog.close()
    settle()
    panel.on_service_settings()
    assert panel.settings_language_combo.currentText == "简体中文"
    panel._settings_dialog.grab().save(str(ROOT / ".cache" / "language-settings.png"))
    panel._settings_dialog.close()
    settle()
    assert not hasattr(panel, "computer_box") and not hasattr(panel, "hybrid_box")
    panel._on_vision_selected(False)
    assert not panel._visual_tools_available()
    send_text_probe("Fixture text without vision", False)
    if os.getenv("SLICER_AGENT_LIBRARY_TEST"):
        from DMRIAgentLib.case_panel import CasesWindow
        assert panel.cases_panel.widget.collapsed
        panel.prompt_edit.setPlainText("Fixture library")
        panel.on_send_message()
        for step in ("scene", "save", "scene", "save", "list", "inspect", "edit", "load"):
            wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
            expected = f"slicer_case_{step}" if step in ("save", "load") else "slicer_case_library"
            assert panel.pending_approval and panel.pending_approval["name"] == expected, (step, panel.pending_approval)
            assert step in panel.pending_approval["label"], panel.pending_approval
            panel.approve_button.click()
        wait_for(lambda: not panel._awaiting_response)
        assert any("Local case read back." in x.get("text","") for x in panel.transcript_entries)
        panel.cases_panel.widget.collapsed = False
        library = panel.cases_panel.window
        assert isinstance(library,CasesWindow)
        library.tabs.currentIndex = 1
        history = library.pages[1]
        assert history.title.text == "Agent test" and history.note.text == "Checked"
        assert len(history.records) == 2 and history.record["kind"] == "scene"
        assert list(history.record["files"]) == ["scene.mrb"]
        history.target.currentIndex = 1
        assert history.record["kind"] == "selection" and history.items[0]["label"] == "Source"
        assert list(history.record["files"]) == ["scene.mrb"] and history.export.visible
        nodes = slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
        assert len(nodes) == 2 and source in nodes
        np.testing.assert_array_equal(data, slicer.util.arrayFromVolume(nodes[-1]))
        history.dialog.reject()
        assert panel.cases_panel.widget.collapsed
        panel.on_stop_session()
        print("PASS case skill, dedicated save/load, full and selected MRB, eight approvals, v1 readback and voxel equality", flush=True)
        return
    panel._on_vision_selected(True)
    assert panel._visual_tools_available()
    send_text_probe("Fixture text with vision", True)

    profile = str(panel.llm_mode_combo.itemData(panel.llm_mode_combo.currentIndex))
    with patch.dict(panel._model_profiles[profile], {"image_input": False}):
        assert not panel._visual_tools_available()
        send_text_probe("Fixture text-only model", False)
    # No-approval mode still requires explicit first-use image-sharing consent.
    panel.approval_mode_combo.setCurrentIndex(panel.approval_mode_combo.findData("never"))
    send_with_share_consent("Fixture decline sharing", approved=False)
    wait_for(lambda: not panel._awaiting_response)
    assert any(entry.get("role") == "AGENT" and "View sharing was declined." in entry.get("text", "")
               for entry in panel.transcript_entries)
    assert panel.logic.scene_server._authorization.computer.frame is None
    panel._reset_chat()
    panel.approval_mode_combo.setCurrentIndex(panel.approval_mode_combo.findData("manual"))
    if os.getenv("SLICER_AGENT_SAMPLE") == "ICH-ADAPT2":
        with patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")):
            send_with_share_consent("从CT重建出颅骨和血肿")
            computer = panel.logic.scene_server._authorization.computer
            for expected in ([], [], ["skull"], ["skull", "hematoma_candidate"]):
                wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
                assert panel.pending_approval, "No module approval"
                assert list(computer.ct.nodes) == expected
                panel.approve_button.click()
            wait_for(lambda: not panel._awaiting_response)
            result = readback_ct(computer, source, data)
            assert result["overlap"] == 0 and result["source_unchanged"] and result["visible_3d"]
            panel.undo_draft_button.click()
            assert list(computer.ct.nodes) == ["skull"]
            panel.undo_draft_button.click()
            assert not computer.ct.nodes
            stop_visual_session(panel.logic.scene_server)
        print("PASS: automatic Chinese CT routing, manual module approvals and undo", flush=True)
        return
    if os.getenv("SLICER_AGENT_GROW_TEST"):
        with patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")):
            send_with_share_consent("Test native seed growth on the synthetic sample.")
            server = panel.logic.scene_server
            assert server.hybrid_enabled
            computer = server._authorization.computer
            for stage in ("preview", "apply"):
                wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
                assert panel.pending_approval and panel.target_preview.isVisible(), panel.approval_label.text
                assert not computer.draft and bool(computer.growth) == (stage == "apply")
                panel.approval_card.grab().save(str(ROOT / ".cache" / f"grow-{stage}-approval.png"))
                panel.approve_button.click()
            wait_for(lambda: not panel._awaiting_response)
            assert computer.voxels == 1245 and len(computer.checkpoints) == 1
            panel.undo_draft_button.click()
            assert not computer.voxels
            stop_visual_session(server)
        print("PASS seed approval, native preview, apply, undo", flush=True)
        return
    if os.getenv("SLICER_AGENT_HYBRID_TEST"):
        ct = os.environ.get("SLICER_AGENT_SAMPLE") == "CTBrain"
        expected_mask = (data >= 350) & (data <= 4000) if ct else (data == 9)
        if not ct:
            expected_mask[:, :, :50] = False
        with patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")):
            send_with_share_consent("Test hybrid operation on this sample.")
            server = panel.logic.scene_server
            assert server.hybrid_enabled
            computer = server._authorization.computer
            for phase in ("shell", "python", "polygon"):
                wait_for(lambda: panel.pending_approval is not None or not panel._awaiting_response)
                assert panel.pending_approval, phase
                if phase == "polygon":
                    assert panel.target_preview.isVisible(), panel.approval_label.text
                    assert len(computer.checkpoints) == 1
                    np.testing.assert_array_equal(computer._mask(), expected_mask)
                    assert computer.draft.GetDisplayNode().GetVisibility3D()
                    panel.approval_card.grab().save(str(ROOT / ".cache" / "roi-approval.png"))
                else:
                    assert not computer.draft
                panel.approve_button.click()
            wait_for(lambda: not panel._awaiting_response)
            assert computer.voxels > expected_mask.sum() and len(computer.checkpoints) == 2
            if ct:
                (ROOT / ".cache" / "hybrid-ct.png").write_bytes(computer._state("Red")[2])
                print("Public CT hybrid readback", int(expected_mask.sum()), computer.voxels, flush=True)
            panel.undo_draft_button.click()
            np.testing.assert_array_equal(computer._mask(), expected_mask)
            panel.undo_draft_button.click()
            assert not computer.voxels
            np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
            stop_visual_session(server)
        print("PASS hybrid panel: observe, shell, Slicer Python, observe, polygon preview, undo", flush=True)
        return
    ct = os.environ.get("SLICER_AGENT_SAMPLE") == "CTBrain"
    expected = (data >= 350) & (data <= 4000) if ct else data == 9
    with (
        patch.object(slicer.util, "errorDisplay", side_effect=AssertionError),
        patch.object(slicer.util, "confirmYesNoDisplay", side_effect=AssertionError("Unexpected view consent dialog")),
    ):
        send_with_share_consent("Test a threshold and brush stroke on this sample.")
        server = panel.logic.scene_server
        assert server.hybrid_enabled
        computer = server._authorization.computer
        wait_for(lambda: panel.pending_approval is not None)
        assert not computer.draft
        approval_mode_while_pending(panel)
        assert not computer.draft
        settle()
        _, view, old = computer.frame
        current = computer._state(view)[-1]
        assert old == current, (
            old[:3],
            current[:3],
            [i for i, (x, y) in enumerate(zip(old, current)) if x != y],
        )
        panel.approve_button.click()
        wait_for(lambda: panel.pending_approval is not None)
        assert panel.target_preview.isVisible(), panel.approval_label.text
        np.testing.assert_array_equal(computer._mask(), expected)
        if ct:
            settle()
            panel.approval_card.grab().save(str(ROOT / ".cache" / "ct-approval.png"))
            slicer.util.mainWindow().grab().save(str(ROOT / ".cache" / "ct-panel.png"))
            _, name, old = computer.frame
            current = computer._state(name)[-1]
            assert old == current, "The approval card must not resize or change the observed view"
        panel.approve_button.click()
        wait_for(lambda: not panel._awaiting_response)
        assert computer._mask().sum() > expected.sum()
        panel.undo_draft_button.click()
        np.testing.assert_array_equal(computer._mask(), expected)
        panel.undo_draft_button.click()
        assert not computer._mask().any()
        with patch.object(panel.logic.client, "send_command", return_value={"ok": False}):
            panel._on_vision_selected(False)
            assert not server.computer_enabled and panel.logic.view_revocation_pending
            panel._on_vision_selected(True)
            send_text_probe("Fixture text during failed revocation", False)
            assert panel.logic.view_revocation_pending
        send_with_share_consent("Fixture view after revocation", approved=False)
        wait_for(lambda: not panel._awaiting_response)
        assert not panel.logic.view_revocation_pending and computer.frame is None
        stop_visual_session(server)
        np.testing.assert_array_equal(slicer.util.arrayFromVolume(source), data)
    print("PASS: SlicerAgent panel, consent, service, image, approval and local undo", flush=True)


def readback_ct(computer, source, data):
    import vtk

    overlap = 0
    masks = {}
    visible = True
    seen = np.zeros_like(data, dtype=bool)
    for target, (node, seg, _) in computer.ct.nodes.items():
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(node, seg, source).astype(bool)
        overlap += int((mask & seen).sum())
        seen |= mask
        visible &= bool(node.GetDisplayNode().GetVisibility3D())
        mesh = vtk.vtkPolyData()
        node.GetClosedSurfaceRepresentation(seg, mesh)
        masks[target] = {
            "voxels": int(mask.sum()),
            "surface_cells": mesh.GetNumberOfCells(),
            "slices": int(np.count_nonzero(mask.any(axis=(1, 2)))),
        }
    return {
        "source_unchanged": bool(np.array_equal(data, slicer.util.arrayFromVolume(source))),
        "masks": masks,
        "visible_3d": visible,
        "overlap": overlap,
    }


if __name__ == "__main__":
    if not slicer.app.testingEnabled():
        raise RuntimeError("Use a fresh --testing process")
    try:
        source, data = setup()
        if os.environ.get("SLICER_AGENT_PANEL_TEST"):
            panel_test(source, data)
            slicer.util.exit(0)
        elif os.environ.get("SLICER_AGENT_PROBE_PORT"):
            server = SceneServerController(port=int(os.environ["SLICER_AGENT_PROBE_PORT"]))
            server.start(auth_token=os.environ.pop("SLICER_AGENT_PROBE_TOKEN"))
            roi = bool(os.getenv("SLICER_AGENT_PROBE_ROI"))
            public_roi = roi and os.getenv("SLICER_AGENT_SAMPLE") == "ICH-ADAPT2"
            server.set_computer_use(True, hybrid=public_roi and not os.getenv("SLICER_AGENT_PROBE_GROW"))
            if public_roi:
                from DMRIAgentLib.ct_reconstruction import CTDrafts

                # Fixed central example slice. The model receives no seed or contour.
                CTDrafts.show_brain_window(source, (None, [256, 256, 20]))
                settle()
            print("Test Slicer ready", flush=True)
            # Process only the isolated test scene until the parent requests shutdown.
            loop = qt.QEventLoop()
            done = Path(os.environ["SLICER_AGENT_PROBE_DONE"])
            timer = qt.QTimer()
            timer.connect("timeout()", lambda: loop.quit() if done.exists() else None)
            timer.start(250)
            qt.QTimer.singleShot(300000, loop.quit)
            loop.exec_()
            timer.stop()
            computer = server._authorization.computer
            server.stop()
            if computer.ct.nodes:
                import ScreenCapture

                settle()
                ScreenCapture.ScreenCaptureLogic().captureImageFromView(None, str(done.with_suffix(".png")))
                done.with_suffix(".json").write_text(json.dumps(readback_ct(computer, source, data)))
            elif computer.draft and roi:
                settle()
                actual = computer._mask()
                score = {}
                if not public_roi:
                    # Ground truth is used only here, after the model has stopped.
                    target = np.zeros_like(actual)
                    target[20, :, 50:] = data[20, :, 50:] == 9
                    overlap = int((actual & target).sum())
                    score = dict(reference=int(target.sum()), intersection=overlap,
                                 dice=float(2 * overlap / (actual.sum() + target.sum())))
                computer.undo()
                done.with_suffix(".json").write_text(json.dumps({
                    "source_unchanged": bool(np.array_equal(slicer.util.arrayFromVolume(source), data)),
                    "voxels": int(actual.sum()), **score,
                    "slices": np.flatnonzero(actual.any(axis=(1, 2))).tolist(),
                    "undo": bool(not computer._mask().any()),
                }))
            elif computer.draft:
                import ScreenCapture

                settle()
                ScreenCapture.ScreenCaptureLogic().captureImageFromView(None, str(done.with_suffix(".png")))
                done.with_suffix(".json").write_text(
                    json.dumps(
                        {
                            "voxels": int(computer._mask().sum()),
                            "source_unchanged": bool(
                                np.array_equal(slicer.util.arrayFromVolume(source), data)
                            ),
                            "visible_3d": bool(computer.draft.GetDisplayNode().GetVisibility3D()),
                        }
                    )
                )
            slicer.util.exit(0)
        elif os.environ.get("SLICER_AGENT_SAMPLE") == "CTBrain":
            public_ct(source, data)
            slicer.util.exit(0)
        else:
            check_growth(source, data)
            check_roi(source, data)
            check(source, data)
            slicer.util.exit(0)
    except Exception:
        traceback.print_exc()
        slicer.util.exit(1)
