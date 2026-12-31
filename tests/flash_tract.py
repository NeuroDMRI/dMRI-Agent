"""Real text-only Flash run against a fresh, authenticated Slicer + SlicerDMRI scene.

Run .venv/bin/python -B tests/flash_tract.py --live. Set TRACT_PROBE_APP to
test an installed copy. Add --dwi to launch with only the public DWI loaded.
Add --followup after --dwi for a second request in the same session. The model
sees the normal text-tool catalogue. Only the sample-specific subset can execute.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("TRACT_PROBE_APP", ROOT)).resolve()
DATA = ROOT / ".cache/book-audit/diffusion"
TASK = "帮我重建左侧皮质脊髓束"
FOLLOWUP = "再做右侧" if "--followup" in sys.argv else ""
ALLOWED = {
    "slicer_bundle",
    "mcp_slicer_list_nodes",
    "slicer_manual",
    "slicer_case",
    "list_protocols",
    "load_protocol",
    "load_protocol_resource",
}
FIXTURES = {
    "WholeBrain-Fibers.vtp": "7f3ac92ea2f8b665830debff3b1af4c41d76db2e80308e79292c1e1477ad5c63",
    "Baseline.nrrd": "041a6c8a0255e374f7a38cb6a49cc235a32ac9cd21995298c930d69dadd02e30",
    "BrainMask.nrrd": "ae24c4bf6e4791bf71593ae6c0a31413081629d7373249e27363d46052fe4b86",
}


DWI = DATA.parent / "fixtures"
DWI_HASHES = {
    "dwi.nhdr": "7666d83bc205382e418444ea60ab7df6dba6a0bd684933df8809da6b476b0fed",
    "dwi.raw.gz": "cf03fd53583dc05120d3314d0a82bdf5946799b1f72f2a7f08963f3fd24ca692",
}
FROM_DWI = (
    os.environ.get("TRACT_FROM_DWI") == "1"
    if os.environ.get("TRACT_SCENE_TOKEN")
    else "--dwi" in sys.argv
)


def clean(value):
    if isinstance(value, dict):
        return {
            k: clean(v)
            for k, v in value.items()
            if k.lower()
            not in {"token", "secret", "api_key", "authorization", "reasoning_content"}
        }
    if isinstance(value, list):
        return [clean(v) for v in value]
    if not isinstance(value, str):
        return value
    for key in ("LLM_API_KEY", "DMRI_SERVICE_TOKEN", "TRACT_SCENE_TOKEN"):
        if os.environ.get(key):
            value = value.replace(os.environ[key], "[hidden]")
    value = re.sub(r"(?<=/slicer/)[a-f0-9]{64}(?=/)", "[session]", value)
    value = value.replace(str(APP), "$APP").replace(str(Path.home()), "$HOME")
    return re.sub(
        r"(?i)sk-[a-z0-9_-]{10,}|Bearer +[^\s\x22]+|[A-Za-z0-9+/=]{500,}",
        "[hidden]",
        value,
    )


def save(path, report):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(clean(report), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    tmp.replace(path)


def elapsed(start):
    return round(time.perf_counter() - start, 4)


def verify_fixtures():
    assets = {DATA / name: digest for name, digest in FIXTURES.items()}
    if FROM_DWI:
        assets.update({DWI / name: digest for name, digest in DWI_HASHES.items()})
    for path, expected in assets.items():
        if (
            path.resolve() != path
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise ValueError(f"Unexpected test fixture {path.name}")


def geometry_digest(node):
    """Ignore visualization pipeline timestamps and compare actual streamline geometry."""
    from vtk.util.numpy_support import vtk_to_numpy

    poly = node.GetPolyData()
    digest = hashlib.sha256()
    for data in (
        poly.GetPoints().GetData(),
        poly.GetLines().GetOffsetsArray(),
        poly.GetLines().GetConnectivityArray(),
    ):
        digest.update(memoryview(vtk_to_numpy(data)).cast("B"))
    return digest.hexdigest()


def dwi_digest(node):
    import slicer
    from vtk.util.numpy_support import vtk_to_numpy

    digest = hashlib.sha256()
    for data in (
        slicer.util.arrayFromVolume(node),
        vtk_to_numpy(node.GetBValues()),
        vtk_to_numpy(node.GetDiffusionGradients()),
    ):
        digest.update(memoryview(data).cast("B"))
    return digest.hexdigest()


def readback(out, source, source_stamp, mask):
    """Run only after Flash has stopped. Save the actual output and a separate QC view."""
    import numpy as np
    import slicer
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    from ScreenCapture import ScreenCaptureLogic

    scene = slicer.mrmlScene
    output_id = (out / "done").read_text().strip()
    if not output_id:
        raise RuntimeError("No output node was returned by the agent")
    node = scene.GetNodeByID(output_id)
    if (
        not node
        or node == source
        or not node.IsA("vtkMRMLFiberBundleNode")
        or node.GetParentTransformNode()
        or not node.GetPolyData()
    ):
        raise RuntimeError("Expected a separate fiber bundle in RAS")
    raw_checks = {}
    if FROM_DWI:
        dwi = source
        source = node.GetNodeReference("SlicerAgent.source")
        mask = node.GetNodeReference("SlicerAgent.brainMask")
        if (
            not source
            or not mask
            or source.GetNodeReference("SlicerAgent.dwi") != dwi
            or mask.GetNodeReference("SlicerAgent.dwi") != dwi
        ):
            raise RuntimeError("Missing DWI provenance")
        raw_checks["dwi_unchanged"] = dwi_digest(dwi) == source_stamp
        # Only after Flash has stopped, independently compare the regenerated inputs.
        ref = slicer.util.loadFiberBundle(str(DATA / "WholeBrain-Fibers.vtp"))
        ref_mask = slicer.util.loadLabelVolume(
            str(DATA / "BrainMask.nrrd"), {"show": False}
        )
        ref.SetDisplayVisibility(False)
        source_stamp = geometry_digest(source)

        def coords(n):
            p = n.GetPolyData()
            return vtk_to_numpy(p.GetPoints().GetData())[
                vtk_to_numpy(p.GetLines().GetConnectivityArray())
            ]

        raw_checks["same_tractogram"] = np.array_equal(
            coords(source), coords(ref)
        ) and np.array_equal(
            vtk_to_numpy(source.GetPolyData().GetLines().GetOffsetsArray()),
            vtk_to_numpy(ref.GetPolyData().GetLines().GetOffsetsArray()),
        )
        raw_checks["same_mask"] = np.array_equal(
            slicer.util.arrayFromVolume(mask), slicer.util.arrayFromVolume(ref_mask)
        )
        scene.RemoveNode(ref)
        scene.RemoveNode(ref_mask)
    poly = node.GetPolyData()
    if not poly.GetNumberOfLines() or not poly.GetNumberOfPoints():
        raise RuntimeError("Empty result")
    result = dict(
        node_id=output_id,
        name=node.GetName(),
        lines=poly.GetNumberOfLines(),
        points=poly.GetNumberOfPoints(),
        source_lines=source.GetPolyData().GetNumberOfLines(),
        source_unchanged=raw_checks.get("dwi_unchanged")
        if FROM_DWI
        else geometry_digest(source) == source_stamp,
        **raw_checks,
        visible=bool(
            node.GetLineDisplayNode() and node.GetLineDisplayNode().GetVisibility()
        ),
    )
    storage = scene.AddNewNodeByClass("vtkMRMLFiberBundleStorageNode")
    storage.SetCoordinateSystem(storage.CoordinateSystemRAS)
    storage.SetFileName(str(out / "result.vtp"))
    if not storage.WriteData(node):
        raise RuntimeError("Could not export output")
    result["sha256"] = hashlib.sha256((out / "result.vtp").read_bytes()).hexdigest()
    coords = vtk_to_numpy(poly.GetPoints().GetData())
    ids = vtk_to_numpy(poly.GetLines().GetConnectivityArray())
    offsets = vtk_to_numpy(poly.GetLines().GetOffsetsArray())
    a, b = coords[ids[offsets[:-1]]], coords[ids[offsets[1:] - 1]]
    sup = np.where(a[:, 2] > b[:, 2], a[:, 0], b[:, 0])
    matrix = vtk.vtkMatrix4x4()
    mask.GetIJKToRASMatrix(matrix)
    ijk = np.argwhere(slicer.util.arrayFromVolume(mask) > 0)[:, ::-1]
    transform = slicer.util.arrayFromVTKMatrix(matrix)
    mid = float(np.median(ijk @ transform[0, :3] + transform[0, 3]))
    result["independent_check"] = {
        "method": "Superior endpoint RAS X vs brain-mask median RAS X. Geometry only, no tract annotation.",
        "mask_median_x_mm": mid,
        "endpoint_median_x_mm": float(np.median(sup)),
        "left": int((sup < mid).sum()),
        "right": int((sup > mid).sum()),
        "midplane": int((sup == mid).sum()),
    }
    save(out / "scene.json", result)
    # The QC camera is a local test artifact. Never present it as Flash's own view.
    widget = slicer.app.layoutManager().threeDWidget(0)
    view = widget.threeDView()
    capture = ScreenCaptureLogic()
    slicer.util.forceRenderAllViews()
    capture.captureImageFromView(view, str(out / "view.png"))
    source.SetDisplayVisibility(False)
    node.GetLineDisplayNode().SetVisibility(True)
    renderer = view.renderWindow().GetRenderers().GetFirstRenderer()
    camera = renderer.GetActiveCamera()
    center = (transform @ np.r_[ijk.mean(axis=0), 1])[:3]
    camera.SetFocalPoint(*center)
    camera.SetPosition(*(center + [0, 500, 0]))
    camera.SetViewUp(0, 0, 1)
    camera.ParallelProjectionOn()
    camera.SetParallelScale(120)
    renderer.ResetCameraClippingRange()
    view.forceRender()
    capture.captureImageFromView(view, str(out / "anterior.png"))
    return result


def slicer_process():
    import qt
    import slicer

    sys.path.insert(0, str(APP / "slicer_extension/DMRIAgentSlicer"))
    from DMRIAgentLib.scene_server import SceneServerController

    out = Path(os.environ["TRACT_RUN_DIR"])
    server = SceneServerController(port=int(os.environ["TRACT_PORT"]))
    try:
        verify_fixtures()
        scene = slicer.mrmlScene
        if any(
            scene.GetNumberOfNodesByClass(cls)
            for cls in (
                "vtkMRMLVolumeNode",
                "vtkMRMLFiberBundleNode",
                "vtkMRMLSegmentationNode",
            )
        ):
            raise RuntimeError("Expected a fresh scene")
        start = time.perf_counter()
        if FROM_DWI:
            source = slicer.util.loadVolume(str(DWI / "dwi.nhdr"), {"show": False})
            if not source.IsA("vtkMRMLDiffusionWeightedVolumeNode"):
                raise RuntimeError("Expected DWI")
            source.SetName("DWI")
            baseline = mask = None
            source_stamp = dwi_digest(source)
        else:
            baseline = slicer.util.loadVolume(
                str(DATA / "Baseline.nrrd"), {"show": False}
            )
            mask = slicer.util.loadLabelVolume(
                str(DATA / "BrainMask.nrrd"), {"show": False}
            )
            source = slicer.util.loadFiberBundle(str(DATA / "WholeBrain-Fibers.vtp"))
            baseline.SetName("Baseline")
            mask.SetName("BrainMask")
            source.SetName("WholeBrain")
            source.SetDisplayVisibility(False)
            slicer.util.setSliceViewerLayers(
                background=baseline, label=None, foreground=None
            )
            slicer.util.resetSliceViews()
            slicer.app.processEvents()
            if source.GetPolyData().GetNumberOfLines() != 6988:
                raise ValueError("Unexpected sample line count")
            source_stamp = geometry_digest(source)
        server.start(auth_token=os.environ.pop("TRACT_SCENE_TOKEN"))
        save(
            out / "ready.json",
            {
                "source_id": source.GetID(),
                "input_kind": "dwi" if FROM_DWI else "tractogram",
                "reference_id": mask.GetID() if mask else None,
                "baseline_id": baseline.GetID() if baseline else None,
                "slicer": slicer.app.applicationVersion,
                "load_seconds": elapsed(start),
            },
        )
        loop, timer = qt.QEventLoop(), qt.QTimer()
        timer.connect(
            "timeout()", lambda: loop.quit() if (out / "done").exists() else None
        )
        timer.start(150)
        qt.QTimer.singleShot(1800000, loop.quit)
        loop.exec_()
        timer.stop()
        server.stop()
        readback(out, source, source_stamp, mask)
        if (out / "right" / "done").is_file():
            readback(out / "right", source, source_stamp, mask)
        slicer.util.exit(0)
    except Exception as exc:
        save(out / "scene_error.json", {"error": str(exc), "type": type(exc).__name__})
        slicer.util.exit(1)


def run_agent(out, report):
    from backend.agent_server import AgentServer, build_tools, build_env_context

    def checked_tools(*args, **kwargs):
        specs = build_tools(*args, **kwargs)
        if not {"slicer_bundle", "mcp_slicer_list_nodes"} <= specs.keys():
            raise RuntimeError("Missing live tool binding for this test")
        return specs

    t0 = time.perf_counter()
    report.update(events=[], receipts=[], answer="", approval="auto", vision=False)

    def record(kind, data):
        report["events"].append(dict(t=elapsed(t0), kind=kind, data=clean(data)))
        save(out / "report.json", report)

    class Probe(AgentServer):
        def _wait_for_tool_approval(self, call_id):
            record("manual_approval_unavailable", {"callId": call_id})
            return False

        def _execute_tool(self, spec, args):
            if self._approval_mode != "auto":
                raise RuntimeError("Unexpected approval mode")
            if spec.tool.name not in ALLOWED:
                record("outside_sample", spec.tool.name)
                return (
                    "[error] This operation is outside the isolated public-sample run.",
                    0.0,
                )
            if spec.tool.name == "mcp_slicer_list_nodes" and args.get(
                "include_system_nodes"
            ):
                return "[error] System nodes are outside this sample.", 0.0
            value, duration = super()._execute_tool(spec, args)
            if spec.tool.name == "slicer_bundle":
                try:
                    receipt = json.loads(value) if isinstance(value, str) else value
                except ValueError:
                    receipt = {"error": str(value)}
                report["receipts"].append(
                    dict(args=args, seconds=duration, result=receipt)
                )
                record("bundle_complete", {"seconds": duration})
            return clean(value), duration

        def _log_event(self, kind, payload):
            if kind in {
                "tool_review",
                "tool_call_start",
                "llm_stream_start",
                "llm_stream_end",
                "llm_usage",
                "tool_call_approval",
                "error_summary",
                "tool_proposed",
            }:
                record(kind, payload)
            if kind == "tool_call_response":
                if payload["name"] != "slicer_bundle":
                    payload = dict(payload, output=payload.get("output", "")[:1800])
                record(kind, payload)

        def emit(self, payload):
            kind = payload["type"]
            if kind == "content":
                report["answer"] += str(payload["value"])
            elif kind in {"error", "finished"}:
                record(kind, payload.get("value"))

    def turns():
        yield dict(type="command", name="auto_review_on")
        for index, text in enumerate([TASK, FOLLOWUP] if FOLLOWUP else [TASK]):
            if index and not any(
                r["result"].get("ok") and r["result"].get("side") == "left"
                for r in report["receipts"]
            ):
                break
            mark = len(report["events"])
            start = time.perf_counter()
            yield dict(
                type="user_input",
                mode="execute",
                response_language="zh-CN",
                text=text,
                turn_id=f"public-tract-{index}",
            )
            report.setdefault("turns", []).append(
                dict(
                    task=text,
                    seconds=elapsed(start),
                    start_event=mark,
                    end_event=len(report["events"]),
                )
            )
        yield dict(type="shutdown")

    messages = turns()
    with (
        patch("backend.agent_server.InputReader") as reader,
        patch("backend.agent_server.build_tools", checked_tools),
        patch(
            "backend.agent_server.build_env_context",
            lambda cwd: clean(build_env_context(cwd)),
        ),
    ):
        reader.return_value.get.side_effect = lambda: next(messages)
        agent = Probe()
        report["tools"] = sorted(agent.tool_specs)
        report["agent_setup_seconds"] = elapsed(t0)
        started = time.perf_counter()
        agent.run()
        report["agent_seconds"] = elapsed(started)
    if FOLLOWUP:
        right = [
            c["result"]
            for c in report["receipts"]
            if c["result"].get("ok") and c["result"].get("side") == "right"
        ]
        if right:
            (out / "right").mkdir()
            (out / "right" / "done").write_text(right[-1]["node_id"])
    for item in reversed(report["receipts"]):
        result = item["result"]
        if (
            isinstance(result, dict)
            and result.get("node_id")
            and result.get("ok") is True
            and result.get("side") == "left"
        ):
            return str(result["node_id"])
    return ""


def assess_followup(report):
    """Keep correctness separate from tool choice and timing."""
    left, right = report.get("scene_readback", {}), report.get("right_readback", {})
    rows = [r for r in report["receipts"] if r["result"].get("ok")]
    checks = (
        "visible",
        "source_unchanged",
        "dwi_unchanged",
        "same_tractogram",
        "same_mask",
    )
    report["right_verified"] = bool(
        left.get("independent_check", {}).get("left") == left.get("lines") == 76
        and right.get("independent_check", {}).get("right") == right.get("lines") == 87
        and left.get("node_id") != right.get("node_id")
        and all(view.get(k) for view in (left, right) for k in checks)
        and len(report.get("turns", [])) == 2
        and len(rows) == 2
        and all(
            item["result"].get("bundle") == "CST"
            and item["result"].get("side") == side
            and item["result"].get("node_id") == view.get("node_id")
            for item, side, view in zip(rows, ("left", "right"), (left, right))
        )
    )
    if len(rows) == 2:
        previous = rows[0]["result"]
        report["followup_checked_input"] = all(
            previous.get(k) and rows[1]["args"].get(k) == previous[k]
            for k in ("source_id", "reference_id", "input_check")
        )
    for turn in report.get("turns", []):
        events = report["events"][turn["start_event"] : turn["end_event"]]
        usage = [e["data"] for e in events if e["kind"] == "llm_usage"]
        turn["tools"] = [
            e["data"]["name"] for e in events if e["kind"] == "tool_proposed"
        ]
        turn["reviews"] = sum(e["kind"] == "tool_review" for e in events)
        for field in ("totalTokens", "cachedTokens"):
            turn[field] = sum(x.get(field) or 0 for x in usage)


def main():
    from backend.service.scene_auth import derive_scene_auth_token
    from backend.model_config import ModelConfig, resolve_profile_api_key
    from backend.runtime_config import apply_runtime_defaults

    verify_fixtures()
    os.umask(0o077)
    profile = ModelConfig.load().select("deepseek")
    if profile.base_url.rstrip("/") != "https://api.deepseek.com":
        raise RuntimeError("Expected official DeepSeek endpoint")
    key = resolve_profile_api_key(profile)
    if not key:
        raise RuntimeError("No configured DeepSeek profile key")
    parent = ROOT / ".cache/tractcloud"
    parent.mkdir(exist_ok=True)
    out = Path(
        tempfile.mkdtemp(dir=parent, prefix="followup-" if FOLLOWUP else "flash-")
    )
    print("Output", out, flush=True)
    session, token = secrets.token_hex(12), secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="tract-test-") as work:
        os.chdir(work)
        for k in list(os.environ):
            if k.startswith(
                (
                    "LLM_",
                    "DMRI_",
                    "MCP_",
                    "LANGCHAIN_",
                    "LANGSMITH_",
                    "DEEPSEEK_",
                    "SLICER_AGENT_",
                )
            ) or k.endswith("_API_KEY"):
                del os.environ[k]
        os.environ.update(
            DMRI_STATE_HOME=work,
            DMRI_LOG_ROOT=work,
            DMRI_DEFAULT_WORKSPACE=work,
            NO_PROXY="localhost,127.0.0.1,::1",
            no_proxy="localhost,127.0.0.1,::1",
            TRACT_PROBE_APP=str(APP),
            TRACT_FROM_DWI="1" if FROM_DWI else "0",
            TRACT_RUN_DIR=str(out),
            TRACT_PORT=str(port),
        )
        env = dict(
            os.environ, TRACT_SCENE_TOKEN=derive_scene_auth_token(token, session)
        )
        os.environ.update(profile.to_environment(key))
        os.environ.update(
            LLM_MODEL="deepseek-flash",
            DMRI_VISION_ENABLED="0",
            DMRI_WORK_MODE="single",
            LOG_SESSION_ID=session,
            AUTO_APPROVE_TOOLS="0",
            DMRI_SERVICE_TOKEN=token,
            LLM_TIMEOUT_SECONDS="120",
            MCP_SLICER_WEB_SERVER_URL=f"http://127.0.0.1:{port}/slicer",
        )
        apply_runtime_defaults()
        report = dict(
            task=TASK,
            model="deepseek-flash",
            version=(APP / "VERSION").read_text().strip(),
            fixture_sha256=DWI_HASHES if FROM_DWI else FIXTURES,
        )
        exe = os.environ.get(
            "SLICER_EXE", "/Applications/Slicer.app/Contents/MacOS/Slicer"
        )
        t0 = time.perf_counter()
        with (out / "native.log").open("w") as log:
            proc = subprocess.Popen(
                [
                    exe,
                    "--ignore-slicerrc",
                    "--no-splash",
                    "--python-script",
                    str(Path(__file__).resolve()),
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        node_id = ""
        try:
            while not (out / "ready.json").exists():
                if proc.poll() is not None or elapsed(t0) > 240:
                    raise RuntimeError("Slicer startup failed or timed out")
                time.sleep(0.2)
            report["startup_seconds"] = elapsed(t0)
            report["scene"] = json.loads((out / "ready.json").read_text())
            node_id = run_agent(out, report)
        except Exception as exc:
            report["error"] = clean(f"{type(exc).__name__}: {exc}")
        finally:
            (out / "done").write_text(node_id)
            try:
                proc.wait(timeout=90)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=15)
            report["total_seconds"] = elapsed(t0)
            report["slicer_exit"] = proc.returncode
            log_path = out / "native.log"
            native = log_path.read_text(errors="replace").replace(
                env["TRACT_SCENE_TOKEN"], "[session]"
            )
            log_path.write_text(clean(native), encoding="utf-8")
            for name in ("scene", "scene_error"):
                if (out / f"{name}.json").exists():
                    report[name + "_readback"] = json.loads(
                        (out / f"{name}.json").read_text()
                    )
            if "scene_readback" in report:
                data = report["scene_readback"]
                report["left_superior_endpoints_only"] = (
                    data["independent_check"]["left"] == data["lines"]
                )
            if FOLLOWUP:
                path = out / "right" / "scene.json"
                report["right_readback"] = (
                    json.loads(path.read_text()) if path.is_file() else {}
                )
                assess_followup(report)
            save(out / "report.json", report)
        if (
            not node_id
            or (FOLLOWUP and not report.get("right_verified"))
            or proc.returncode
            or "error" in report
            or any(e["kind"] == "error" for e in report.get("events", []))
            or not report.get("left_superior_endpoints_only")
            or not report.get("scene_readback", {}).get("source_unchanged")
            or (
                FROM_DWI
                and not all(
                    report["scene_readback"].get(key)
                    for key in ("same_mask", "same_tractogram")
                )
            )
        ):
            raise SystemExit("Incomplete Flash run. Inspect report.json")
        print("Agent seconds", report["agent_seconds"], "output", node_id, flush=True)


if __name__ == "__main__":
    if os.environ.get("TRACT_SCENE_TOKEN"):
        slicer_process()
    elif sys.argv[1:] in (
        ["--live"],
        ["--live", "--dwi"],
        ["--live", "--dwi", "--followup"],
    ):
        sys.path.insert(0, str(APP))
        main()
    else:
        raise SystemExit(
            "Use --live for the explicit DeepSeek Flash public sample run."
        )
