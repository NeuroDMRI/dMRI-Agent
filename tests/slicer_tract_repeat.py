"""Offline SlicerDMRI repeat/negative tests on hash-checked public DWIVolume.

Run .venv/bin/python -B tests/slicer_tract_repeat.py from the checkout.
TRACT_PROBE_APP can point to an installed backend and Slicer extension.
The local CPU runtime must already be installed. No LLM profile is opened.
"""

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import flash_tract as sample


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def inventory():
    from backend.slicer_tools import mcp_slicer_list_nodes

    data = json.loads(mcp_slicer_list_nodes())
    check(data.get("ok") and not data.get("hints_incomplete"), "Scene listing failed")
    return {
        key: data.get(key, []) for key in ("dwi_volumes", "fiber_bundles", "labelmaps")
    }


def conflicting_mask(dwi_id, mask_id):
    """Load a second copy of the public data with distinct DWI provenance."""
    from backend.slicer_tools import _wrap_python_code_with_capture
    from backend.slicer_transport import _execute_python_via_mcp

    code = f"""
import numpy as np
import slicer
import vtk
scene = slicer.mrmlScene
original = scene.GetNodeByID({mask_id!r})
dwi = slicer.util.loadVolume({str(sample.DWI / "dwi.nhdr")!r}, {{"show":False}})
mask = slicer.util.loadLabelVolume({str(sample.DATA / "BrainMask.nrrd")!r}, {{"show":False}})
if dwi.GetID() == {dwi_id!r} or mask.GetID() == original.GetID():
    raise RuntimeError("Expected separate control nodes")
mask.SetNodeReferenceID("SlicerAgent.dwi", dwi.GetID())
def grid(volume):
    m = vtk.vtkMatrix4x4()
    volume.GetIJKToRASMatrix(m)
    return slicer.util.arrayFromVTKMatrix(m)
__execResult = dict(
    dwi_id=dwi.GetID(), reference_id=mask.GetID(),
    same_grid=bool(np.allclose(grid(original), grid(mask))),
    same_voxels=bool(np.array_equal(slicer.util.arrayFromVolume(original),
                                    slicer.util.arrayFromVolume(mask))))
"""
    ok, response, _, _ = _execute_python_via_mcp(_wrap_python_code_with_capture(code))
    check(ok and response.get("ok"), "Could not prepare the provenance control")
    result = response["result"]
    check(result["same_grid"] and result["same_voxels"], "Control differs from mask")
    return result


def fixture_operation(code):
    """Only runs inside this test's private Slicer instance."""
    from backend.slicer_tools import _wrap_python_code_with_capture
    from backend.slicer_transport import _execute_python_via_mcp

    ok, response, _, _ = _execute_python_via_mcp(_wrap_python_code_with_capture(code))
    check(ok and response.get("ok"), "Fixture operation failed")
    return response["result"]


def exercise(out, report):
    from backend.tractcloud_tool import slicer_bundle

    def call(label, source, bundle, side, mask="", input_check=""):
        start = time.perf_counter()
        result = json.loads(slicer_bundle(source, bundle, side, mask, input_check))
        row = dict(
            trial=label,
            elapsed_s=sample.elapsed(start),
            source=source,
            mask=mask,
            bundle=bundle,
            side=side,
            result=result,
        )
        report["calls"].append(row)
        sample.save(out / "report.json", report)
        print(label, row["elapsed_s"], "s", "ok", result.get("ok"), flush=True)
        return result

    dwi = report["scene"]["source_id"]
    report["before"] = inventory()
    check(
        [r["id"] for r in report["before"]["dwi_volumes"]] == [dwi],
        "Expected only the public DWI",
    )
    check(
        not report["before"]["fiber_bundles"] and not report["before"]["labelmaps"],
        "Unexpected input nodes",
    )
    first = call("left", dwi, "CST", "left")
    check(first.get("ok") is True, "Initial extraction failed")
    source, mask, left = first["source_id"], first["reference_id"], first["node_id"]
    report["left_id"] = left
    right = call("right", dwi, "CST", "right")
    again = call("left_again", dwi, "CST", "left")
    af = call("AF_both", source, "AF", "both", mask, first["input_check"])
    report["after"] = inventory()
    # Keep node IDs and MTime identical while changing the mask in memory.
    flip = f"""
import slicer
data = slicer.util.arrayFromVolume(slicer.mrmlScene.GetNodeByID({mask!r}))
data.flat[0] = 1 - data.flat[0]
__execResult = dict(value=int(data.flat[0]))
"""
    fixture_operation(flip)
    try:
        stale = call("stale_pair", source, "CST", "right", mask, first["input_check"])
        check(
            stale.get("ok") is False and "prior input pair" in stale.get("error", ""),
            "Accepted a follow-up using a modified mask",
        )
    finally:
        fixture_operation(flip)
    bad_source = call("candidate_as_source", left, "CST", "left", mask)
    report["control"] = conflicting_mask(dwi, mask)
    bad_mask = call(
        "mismatched_mask", source, "CST", "left", report["control"]["reference_id"]
    )
    report["after_controls"] = inventory()

    check(
        not first.get("classification_cached"),
        "New isolated scene unexpectedly reused classification",
    )
    for result in (right, again, af):
        check(
            result.get("ok") is True and result.get("classification_cached") is True,
            "Missing cached classification",
        )
    for result in (right, again):
        prep = result.get("preparation", {})
        check(
            prep.get("reused") is True
            and prep.get("dwi_id") == dwi
            and prep.get("source_id") == source
            and prep.get("reference_id") == mask,
            "DWI tracking repeated",
        )
    for result, side, count in (
        (first, "left", 76),
        (right, "right", 87),
        (again, "left", 76),
    ):
        check(
            result["side"] == side
            and result["selected_lines"] == result["verified_lines"] == count,
            "CST count or side changed",
        )
        check(
            result["readback"]["superior_endpoints"][side] == count,
            "CST side check failed",
        )
    check(
        again.get("reused_output") is True and again["node_id"] == left,
        "Duplicate left output",
    )
    check(
        af["bundle"] == "AF" and af["side"] == "both" and af["verified_lines"] > 0,
        "No valid AF output",
    )
    # Any transport/runtime failure also returns ok=false. Require the rejection
    # to be for provenance, not a broken worker or the 200-streamline minimum.
    check(
        bad_source.get("ok") is False
        and "subset" in bad_source.get("error", "").lower(),
        "Expected rejection for a candidate source",
    )
    check(
        bad_mask.get("ok") is False
        and any(
            term in bad_mask.get("error", "").lower()
            for term in ("not paired", "different dwi")
        ),
        "Expected rejection for an unrelated mask",
    )

    nodes = {row["id"]: row for row in report["after"]["fiber_bundles"]}
    expected = {source, left, right["node_id"], af["node_id"]}
    check(
        len(expected) == 4 and set(nodes) == expected,
        "Unexpected duplicate/missing bundle",
    )
    check(
        nodes[source]["kind"] == "whole_brain"
        and nodes[source]["lines"] == 6988
        and nodes[source]["reference_id"] == mask
        and nodes[source]["dwi_id"] == dwi,
        "Wrong whole-brain input",
    )
    check([r["id"] for r in report["after"]["labelmaps"]] == [mask], "Duplicate mask")
    check(report["after"]["labelmaps"][0]["dwi_id"] == dwi, "Missing mask provenance")
    for result in (first, right, again, af):
        node = nodes[result["node_id"]]
        check(
            result["device"] == "cpu" and result["input_lines"] == 6988,
            "Unexpected worker or input",
        )
        check(
            node["kind"] == "candidate" and node["lines"] == result["verified_lines"],
            "Invalid candidate hint",
        )
        check(
            node["source_id"] == source
            and node["reference_id"] == mask
            and node["dwi_id"] == dwi,
            "Incorrect output provenance",
        )
        check(
            node["side"] == result["side"] and node["bundle"] == result["bundle"],
            "Wrong bundle hint",
        )
    check(
        {r["id"] for r in report["after_controls"]["fiber_bundles"]} == expected,
        "Rejected extraction changed bundles",
    )

    # Simulate in-place edits without VTK Modified(). Restore both inputs even
    # when the stale-input check fails. The isolated right candidate stays edited.
    report["edit_checks"] = fixture_operation(f"""
import slicer
from DMRIAgentLib import tract_bridge as tc
from vtk.util.numpy_support import vtk_to_numpy
scene=slicer.mrmlScene
src,mask,stamp=tc._inputs({source!r},{mask!r})
changes={{}}
for key, volume in [("dwi",scene.GetNodeByID({dwi!r})), ("mask",mask)]:
    voxels=slicer.util.arrayFromVolume(volume)
    before=voxels.flat[0]
    try:
        voxels.flat[0]=0 if before else 1
        try:
            tc.materialize(src.GetID(),mask.GetID(),"",stamp,"CST","left",76)
        except (ValueError,RuntimeError) as exc:
            changes[key]="changed" in str(exc).lower()
    finally:
        voxels.flat[0]=before
points=vtk_to_numpy(scene.GetNodeByID({right["node_id"]!r}).GetPolyData().GetPoints().GetData())
points[0,0]+=1.
changes["edited_x"]=float(points[0,0])
__execResult=changes
""")
    check(
        all(report["edit_checks"].get(k) for k in ("dwi", "mask")),
        "Stale input accepted",
    )
    replacement = call("after_manual_edit", source, "CST", "right", mask)
    check(
        replacement.get("ok")
        and replacement.get("classification_cached") is True
        and replacement.get("reused_output") is False
        and replacement["node_id"] != right["node_id"],
        "Edited output was reused",
    )
    saved_x = fixture_operation(f"""
import slicer
__execResult = dict(x=float(slicer.mrmlScene.GetNodeByID({right["node_id"]!r}).GetPolyData().GetPoint(0)[0]))
""")
    report["edit_checks"]["preserved"] = saved_x["x"] == report["edit_checks"].pop(
        "edited_x"
    )
    check(report["edit_checks"]["preserved"], "Manual edit was overwritten")


def main():
    sample.FROM_DWI = True
    sample.verify_fixtures()
    sys.path.insert(0, str(sample.APP))
    from backend.service.scene_auth import derive_scene_auth_token

    os.umask(0o077)
    parent = sample.ROOT / ".cache/tractcloud"
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=parent, prefix="repeat-"))
    print("Output", out, flush=True)
    report = dict(
        version=(sample.APP / "VERSION").read_text().strip(),
        fixture_sha256=sample.DWI_HASHES,
        calls=[],
        ok=False,
    )

    runtime = (
        os.environ.get("SLICERAGENT_TRACTCLOUD_HOME")
        or Path.home() / ".local/share/dmri-agent/tractcloud-cpu"
    )
    exe = os.environ.get("SLICER_EXE", "/Applications/Slicer.app/Contents/MacOS/Slicer")
    session, token = secrets.token_hex(12), secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="tract-repeat-") as work:
        # Only this fresh instance receives the one-time loopback route.
        env = {
            k: os.environ[k]
            for k in (
                "PATH",
                "HOME",
                "TMPDIR",
                "USER",
                "LOGNAME",
                "LANG",
                "LC_ALL",
                "DISPLAY",
                "SYSTEMROOT",
                "USERPROFILE",
                "TEMP",
                "TMP",
                "LOCALAPPDATA",
            )
            if k in os.environ
        }
        env.update(
            DMRI_STATE_HOME=work,
            DMRI_LOG_ROOT=work,
            DMRI_DEFAULT_WORKSPACE=work,
            NO_PROXY="localhost,127.0.0.1,::1",
            no_proxy="localhost,127.0.0.1,::1",
            TRACT_RUN_DIR=str(out),
            TRACT_PROBE_APP=str(sample.APP),
            TRACT_FROM_DWI="1",
            TRACT_PORT=str(port),
        )
        os.environ.clear()
        os.environ.update(
            env,
            SLICERAGENT_TRACTCLOUD_HOME=str(runtime),
            LOG_SESSION_ID=session,
            DMRI_SERVICE_TOKEN=token,
            MCP_SLICER_WEB_SERVER_URL=f"http://127.0.0.1:{port}/slicer",
        )
        env["TRACT_SCENE_TOKEN"] = derive_scene_auth_token(token, session)
        start = time.perf_counter()
        with (out / "native.log").open("w") as log:
            proc = subprocess.Popen(
                [
                    exe,
                    "--ignore-slicerrc",
                    "--no-splash",
                    "--python-script",
                    str(Path(sample.__file__).resolve()),
                ],
                cwd=work,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        try:
            while not (out / "ready.json").exists():
                check(
                    proc.poll() is None and sample.elapsed(start) < 240,
                    "Slicer startup failed",
                )
                time.sleep(0.2)
            report["startup_seconds"] = sample.elapsed(start)
            report["scene"] = json.loads((out / "ready.json").read_text())
            check(report["scene"]["input_kind"] == "dwi", "Expected DWI mode")
            exercise(out, report)
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            marker = out / "done.tmp"
            marker.write_text(report.get("left_id", ""))
            marker.replace(out / "done")
            try:
                proc.wait(timeout=90)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=15)
            log = out / "native.log"
            log.write_text(
                sample.clean(
                    log.read_text(errors="replace").replace(
                        env["TRACT_SCENE_TOKEN"], "[session]"
                    )
                )
            )
            report.update(
                total_seconds=sample.elapsed(start), slicer_exit=proc.returncode
            )
            for key in ("scene", "scene_error"):
                path = out / f"{key}.json"
                if path.exists():
                    report[key + "_readback"] = json.loads(path.read_text())
            qc = report.get("scene_readback", {})
            report["ok"] = (
                "error" not in report
                and proc.returncode == 0
                and qc.get("node_id") == report.get("left_id")
                and all(
                    qc.get(k) for k in ("same_mask", "same_tractogram", "dwi_unchanged")
                )
                and qc.get("lines") == 76
                and qc.get("independent_check", {}).get("left") == 76
            )
            sample.save(out / "report.json", report)
    if not report["ok"]:
        raise SystemExit("Repeat regression failed. Inspect report.json")
    print("Repeat regression passed", flush=True)


if __name__ == "__main__":
    main()
