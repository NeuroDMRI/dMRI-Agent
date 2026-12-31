"""Fast native smoke check of live SlicerAgent view helpers on public fixtures."""

from pathlib import Path
import json
import sys
import traceback
import slicer

here = Path(__file__).resolve().parent
root = here.parents[1]
sys.path.insert(0, str(here))
sys.path.insert(0, str(root / "slicer_extension/DMRIAgentSlicer"))
from DMRIAgentLib import slicer_agent as sa
import diffusion

out = root / "dist/book-audit/evidence"
fixtures = root / ".cache/book-audit/fixtures"
try:
    assert not slicer.mrmlScene.GetNumberOfNodesByClass("vtkMRMLVolumeNode")
    slicer.app.layoutManager().setLayout(
        slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView
    )
    slicer.app.processEvents()
    n = slicer.util.loadVolume(str(fixtures / "CT-brain.nrrd"))
    with sa.bind(object()):
        first = sa.show_volume(n.GetID(), "CT-Soft-Tissue", cut_front=0.25)
        assert first["visible"] and first["cropped"]
        assert (
            first["roi_id"]
            == sa.show_volume(n, "CT-Soft-Tissue", cut_front=0.3)["roi_id"]
        )
        n2 = diffusion.prepare("3.4", fixtures)["dti"]
        slicer.util.setSliceViewerLayers(background=n2, fit=True)
        slicer.util.resetSliceViews()
        second = sa.show_tensor_glyphs(n2)
        assert second["displayed_cells"] > 0 and second["eigenvector"] == "Major"
        from DMRIAgentLib.computer_use import SlicerComputer
        computer = SlicerComputer()
        reports=[]
        for vol in [n2,diffusion.prepare("3.2", fixtures)["dwi"]]:
            slicer.util.setSliceViewerLayers(background=vol, fit=True)
            slicer.app.processEvents()
            def request(action, **kw):
                return computer.handle(json.dumps({"action":action,**kw}).encode())
            before=request("observe",view="Red")
            assert before.get("view_only") and before.get("png"), str(before)[:90]
            assert "intensity_range" not in before
            denial=request("module", frame=before["frame"], module="Volumes")
            assert not denial["ok"] and "navigation only" in denial["error"],denial
            current=request("observe",view="Red")
            blocked=request("observe",view="Red",frame=current["frame"],points=[[404,404]])
            assert not blocked["ok"] and "scalar" in blocked["error"],blocked
            check=request("observe",view="Red")
            moved=request("zoom", frame=check["frame"], factor=1.1)
            assert moved["ok"], moved
            reports.append({"type":before["background_type"],"image":True,"navigation":True,
                            "ct_edits_refused":True,"scalar_sampling_refused":True})
        (out / "view-helpers.json").write_text(json.dumps([first, second, *reports], indent=2))
        print("PASS", first, second, flush=True)
except Exception:
    traceback.print_exc()
    slicer.util.exit(1)
else:
    slicer.util.exit(0)
