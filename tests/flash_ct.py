"""Run a loopback CT integration check. --live also sends public Slicer test views to DeepSeek."""

from __future__ import annotations

import getpass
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
sys.path.insert(0, str(ROOT))
from backend.service.scene_auth import derive_scene_auth_token

TASK = """这是 Slicer 官方公开 CT 样例，请做软件功能测试，不作诊断。
先观察 Red 视图，用 350 到 4000 的原始值做全卷高亮结构阈值分割草稿。
再观察 Red，从实际叠加图上选颅骨青绿色环带上一点，只保留该点的三维连通区，
用 0.85 不透明度显示草稿三维表面，最后观察 3D 确认是否显示。
每次操作前重新观察。若选点没落在草稿上可换位置重试两次。不要保存文件。
最后简述实际执行结果，注明仍有待人工复核的内容。"""


TUNE = """用 Slicer 公开 CT 样例测试阈值交互，不作医学判断。目标是让颅骨样高亮环带在预览中尽量连续，同时减少其他区域的覆盖。
请先看 Red，再用 slicer_observe 的 points 在环带内、环带旁和中央取样，读取真实背景数值。
请你自己选两组不同的原始值阈值，依次建立全卷草稿，每次都重新观察 Red 并比较叠加范围和体素数。
若第一组更合适可以 undo 一次。展示所选草稿的三维表面，最后观察 3D 检查显示，再简述你的选择依据和不足。
只用阈值、必要的撤回和三维显示，不做其他编辑，不保存。每次动作前重新观察。"""


DUAL = "从CT重建出颅骨和血肿"

ROI = """用合成图测试你的手绘能力。请看一次 Red，在这张切片的两个白色区域中，
只沿较大的那个的外缘描一圈，尽量贴边。只靠你的视觉给出约 24 个有序轮廓点，
不调用任何分割算法、阈值、取样或代码。请用一次 slicer_batch 的 polygon 在当前层填充，
保留 preview，利用返回的实际叠加截图复核，报告结果即可。不要调整视图或继续编辑。"""


CT_ROI = """这是一个公开样例上的单层手绘测试，不做诊断。Red 已调到测试切片和合适窗位。
先用 slicer_observe 看一次 Red。仅凭这张截图，沿颅内最明显的大片不规则高亮区外缘描一圈，
跳过颅骨和孤立的小亮点。不明确就停止。请自己选约 32 个有序点（全视图左上角为原点，0 到 999）。
测试图形操作和 Slicer Python 联用。仅调用一次 mcp_slicer_execute_python_code，工具参数 preview 设为 Red。
只用下面两行模板，把 FRAME 和 POINTS 换成实际标识和坐标列表字面量。不要使用其他工具或算法。
from DMRIAgentLib import slicer_agent as sa
__execResult = sa.segment_editor("FRAME").polygon(POINTS).apply()
对照返回的叠加图和体素数简要报告局限，不再编辑、不保存。"""


GROW = """请在已选好的公开 CT 样例 Red 切片上测试原生 Grow from seeds，不做诊断。
仅看一次 Red。请找颅内最明显的大片不规则高亮区域。像人画笔一样，在这个区域深处画两三笔绿色前景种子，
周围用几笔红色背景种子标出不该选的各种区域，包括周围灰暗区域和容易误入的亮骨。避开边缘，不要描轮廓。
全部坐标都请你自己从整幅截图选，左上为原点，0 到 999。用一次 slicer_grow，stage=preview、scope=slice。
看返回的预览，如果有明显误选或漏选可直接用返回帧 refine 追加少量笔画，最多一次。合适后用最新预览帧
调用 slicer_grow 的 apply 保留单层草稿，利用返回图复核。若不可用则停止并说明。只允许 slicer_observe
和 slicer_grow，不用其他工具、不调窗也不保存。简述结果和局限。"""


def checked_polygon_code(code):
    """The live test only executes this fixed template with a frame and literal XY pairs."""
    match = re.fullmatch(
        r"""from DMRIAgentLib import slicer_agent as sa\s+__execResult\s*=\s*"""
        r"""sa\.segment_editor\(["']([a-f0-9]{12})["']\)\.polygon\(([\[\]0-9,\s]+)\)\.apply\(\)""",
        code.strip())
    if not match:
        raise ValueError("Expected the two-line polygon test template")
    points = json.loads(match[2])
    if not (isinstance(points, list) and 3 <= len(points) <= 96 and
            all(isinstance(p, list) and len(p) == 2 and all(type(v) is int and 0 <= v <= 999 for v in p)
                for p in points)):
        raise ValueError("Invalid XY pairs")
    return ("from DMRIAgentLib import slicer_agent as sa\n"
            f"__execResult = sa.segment_editor({match[1]!r}).polygon({points!r}).apply()")


def exercise(live, key, tune, dual, roi=False, hybrid=False, grow=False):
    from backend.runtime_config import apply_runtime_defaults

    apply_runtime_defaults()
    from backend.computer_use import slicer_observe, slicer_edit, slicer_view
    from backend.image_observations import ImageObservation

    first = slicer_observe()
    assert isinstance(first, ImageObservation), str(first)[:180]
    if not live:

        def fresh():
            return slicer_observe().image["capture"]["frame"]

        frame = first.image["capture"]["frame"]
        result = json.loads(slicer_edit(frame, "threshold", low=350, high=4000))
        assert result["verified"] and result["draft_voxels"] == 1251296
        assert "STALE_FRAME" in slicer_edit(frame, "undo")
        assert json.loads(slicer_view(fresh(), "surface", opacity=0.85))["visible"]
        assert json.loads(slicer_edit(fresh(), "undo"))["draft_voxels"] == 0
        return []
    from backend.agent_server import AgentServer
    from backend.image_observations import clear_live_frames, _image_bytes

    clear_live_frames()
    os.environ["LLM_API_KEY"] = key
    responses = []
    allowed = {"slicer_observe", "slicer_edit", "slicer_view", "slicer_batch", "slicer_grow", "slicer_module", "slicer_manual", "slicer_case"}
    if hybrid:
        allowed = {"slicer_observe", "mcp_slicer_execute_python_code"}
    if grow:
        allowed = {"slicer_observe", "slicer_grow"}
    events = iter(
        [
            dict(
                type="user_input",
                text=GROW if grow else CT_ROI if hybrid else ROI if roi else DUAL if dual else TUNE if tune else TASK,
                mode="hybrid" if hybrid else "computer",
                response_language="zh-CN",
                turn_id="ct-test",
            ),
            dict(type="shutdown"),
        ]
    )
    calls = {}

    class Probe(AgentServer):
        def _wait_for_tool_approval(self, call_id):
            if hybrid and call_id.startswith("share_"):
                # The command-line probe is scoped to the selected public CT.
                return True
            return super()._wait_for_tool_approval(call_id)

        def _execute_tool(self, spec, args):
            if spec.tool.name not in allowed:
                raise ValueError("Tool outside this test")
            if hybrid and spec.tool.name == "mcp_slicer_execute_python_code":
                if args.get("preview") != "Red" or len(responses) != 1:
                    raise ValueError("Expected one observed Red view and one Red preview")
                args = dict(code=checked_polygon_code(args["code"]), preview="Red")
            return super()._execute_tool(spec, args)

        def emit(self, payload):
            kind, value = payload["type"], payload.get("value")
            if kind == "tool_call_start":
                assert value["name"] in allowed
                calls[value["callId"]] = {k: v for k, v in value["args"].items() if k != "frame"}
                print(value["name"], value["args"], flush=True)
            if kind == "tool_call_response":
                output = value["output"]
                if output.startswith("[error]"):
                    responses.append({"error": output[:180], "request": calls.get(value["callId"])})
                    print(output[:180], flush=True)
                else:
                    data = ({"reference": output.split()[0]} if output.startswith(("SLICER_MANUAL", "SLICER_CASES"))
                            else json.loads(output))
                    if "image" in data:
                        capture = data["image"]["capture"]
                        if roi:
                            filename = "after.png" if responses else "before.png"
                            Path(filename).write_bytes(_image_bytes(data["image"]))
                            if grow and capture.get("committed") is False:
                                Path("preview.png").write_bytes(_image_bytes(data["image"]))
                                if not Path("first.png").exists():
                                    Path("first.png").write_bytes(_image_bytes(data["image"]))
                        data = {"observed": capture["view"]}
                        if grow and capture.get("effect"):
                            data.update({k: capture[k] for k in ("committed", "candidate_voxels",
                                        "foreground_voxels", "background_voxels", "scope", "locality")})
                            data["request"] = calls[value["callId"]]
                        if "python" in capture:
                            capture = capture["python"]["result"]
                        if "edits" in capture:
                            data.update(edits=capture["edits"], verified=capture["verified"],
                                        request=calls[value["callId"]])
                        if capture.get("samples"):
                            data["samples"] = capture["samples"]
                    else:
                        data["request"] = calls.get(value["callId"])
                    responses.append(data)
                    print(data, flush=True)
            if kind == "error":
                print("Agent error:", str(value).replace(key, "[hidden]")[:300], flush=True)
            if kind == "finished":
                print("Turn finished", value, flush=True)
            if kind == "content":
                print(str(value).replace(key, "[hidden]")[:600], flush=True)

    try:
        with patch("backend.agent_server.InputReader") as reader:
            reader.return_value.get.side_effect = lambda: next(events)
            agent = Probe()
            agent.run()
    finally:
        os.environ.pop("LLM_API_KEY", None)
    return responses


def main(live, tune, dual=False, ich=False, roi=False, grow=False):
    if grow:
        if roi or not ich:
            raise SystemExit("Use --live --grow --ich")
        roi = True
    if roi and (not live or tune or dual):
        raise SystemExit("Use --live --roi [--ich]")
    if dual and not live or ich and not (dual or roi) or dual and tune:
        raise SystemExit("Use --live --dual [--ich] or --live --tune")
    key = getpass.getpass("DeepSeek test key (hidden): ") if live else ""
    with tempfile.TemporaryDirectory(prefix="slicer-ct-") as path:
        done = Path(path) / "finished"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        secret = secrets.token_hex(32)
        session = secrets.token_hex(10)
        token = derive_scene_auth_token(secret, session)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("LLM_", "DMRI_", "DEEPSEEK_", "MCP_", "LANGCHAIN_", "LANGSMITH_"))
        }
        env.update(
            SLICER_AGENT_SAMPLE="ICH-ADAPT2" if ich else "phantom" if roi else "CTBrain",
            SLICER_AGENT_PROBE_ROI="1" if roi else "",
            SLICER_AGENT_PROBE_GROW="1" if grow else "",
            SLICER_AGENT_PROBE_DONE=str(done),
            SLICER_AGENT_PROBE_PORT=str(port),
            SLICER_AGENT_PROBE_TOKEN=token,
        )
        slicer = os.getenv("SLICER_EXE", "/Applications/Slicer.app/Contents/MacOS/Slicer")
        cmd = [
            slicer,
            "--testing",
            "--ignore-slicerrc",
            "--disable-settings",
            "--no-splash",
            "--python-script",
            str(ROOT / "tests/slicer_computer_probe.py"),
        ]
        process = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL)
        try:
            for _ in range(180):
                if process.poll() is not None:
                    raise RuntimeError("Slicer failed to start")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("Slicer startup timeout")
            os.chdir(path)
            for k in list(os.environ):
                if k.startswith(("LLM_", "DMRI_", "LANGCHAIN_", "LANGSMITH_")):
                    del os.environ[k]
            os.environ.update(
                LOG_SESSION_ID=session,
                DMRI_SERVICE_TOKEN=secret,
                DMRI_STATE_HOME=path,
                DMRI_LOG_ROOT=str(Path(path) / "logs"),
                MCP_SLICER_WEB_SERVER_URL=f"http://127.0.0.1:{port}/slicer",
                LLM_MODEL="deepseek-flash",
                LLM_BASE_URL="https://api.deepseek.com",
                DMRI_VISION_ENABLED="1",
                DMRI_WORK_MODE="single",
                AUTO_APPROVE_TOOLS="1",
                LLM_REASONING_EFFORT="high",
                LLM_EXTRA_BODY_JSON='{"thinking":{"type":"enabled"}}',
                LLM_STREAM_RETRY_LIMIT="0",
                LLM_TIMEOUT_SECONDS="45",
            )
            results = exercise(live, key, tune, dual, roi, hybrid=roi and ich and not grow, grow=grow)
        finally:
            done.touch()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)
        assert process.returncode == 0
        for logfile in Path(path).rglob("*.jsonl"):
            raw = logfile.read_bytes()
            assert b"data:image/" not in raw and (not key or key.encode() not in raw)
        assert done.with_suffix(".json").exists(), "No draft produced"
        check = json.loads(done.with_suffix(".json").read_text())
        print("Independent Slicer readback:", check, flush=True)
        assert check["source_unchanged"]
        if live:
            out = ROOT / ".cache"
            out.mkdir(exist_ok=True)
            if roi:
                stem = "flash-grow-ich" if grow else "flash-roi-ich" if ich else "flash-roi"
                if grow and "--repeat" in sys.argv:
                    stem += "-repeat"
                for suffix in (("before", "first", "preview", "after") if grow else ("before", "after")):
                    (out / f"{stem}-{suffix}.png").write_bytes((Path(path) / f"{suffix}.png").read_bytes())
                (out / f"{stem}.json").write_text(
                    json.dumps(dict(model="deepseek-flash", tools=results, check=check), indent=2))
                assert check["slices"] == [20] and check["undo"] and (ich or check["dice"] > 0)
                if grow:
                    assert results[-1]["committed"] and not results[-2]["committed"]
                    assert results[-2]["candidate_voxels"] == results[-1]["candidate_voxels"] == check["voxels"]
                    print("PASS DeepSeek Flash and native Grow from seeds")
                    return
                assert len(results) == 2 and results[0] == {"observed": "Red"}
                assert results[1]["verified"] and [e["action"] for e in results[1]["edits"]] == ["polygon"]
                print("PASS DeepSeek Flash visual ROI")
                return
            stem = (
                ("flash-dual-ich" if ich else "flash-dual-brain")
                if dual
                else "flash-tune"
                if tune
                else "flash-ct"
            )
            (out / f"{stem}.png").write_bytes(done.with_suffix(".png").read_bytes())
            (out / f"{stem}.json").write_text(
                json.dumps(dict(model="deepseek-flash", tools=results, check=check), indent=2)
            )
            if dual:
                expected = {"skull", "hematoma_candidate"} if ich else {"skull"}
                assert set(check["masks"]) == expected
                assert {r.get("module") for r in results if r.get("module")} == {
                    "Volumes",
                    "SegmentEditor",
                    "SegmentStatistics",
                }
                receipt = next(r for r in results if r.get("measurements"))
                assert all(
                    receipt["measurements"][t]["voxels"] == check["masks"][t]["voxels"] for t in expected
                )
                assert check["overlap"] == 0 and all(
                    m["surface_cells"] > 0 for m in check["masks"].values()
                )
            elif tune:
                assert any(r.get("samples") for r in results)
                thresholds = [r for r in results if r.get("action") == "threshold" and r["verified"]]
                assert len({(r["request"]["low"], r["request"]["high"]) for r in thresholds}) >= 2
                assert any(r["draft_voxels"] == check["voxels"] for r in thresholds)
            else:
                assert any(
                    r.get("action") == "keep_component" and r["draft_voxels"] == check["voxels"]
                    for r in results
                )
            assert check["visible_3d"] and results[-1].get("observed") == "3D"
        else:
            assert check["voxels"] == 0
        print("PASS", "DeepSeek Flash" if live else "offline bridge")


if __name__ == "__main__":
    main("--live" in sys.argv, "--tune" in sys.argv, "--dual" in sys.argv, "--ich" in sys.argv,
         "--roi" in sys.argv, "--grow" in sys.argv)
