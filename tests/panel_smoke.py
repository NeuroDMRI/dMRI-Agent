"""Launch the actual module and managed backend against a local streaming model fixture."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.slicer_preview import preview


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        req = json.loads(body)
        assert req["stream"]
        tools = {t["function"]["name"] for t in req.get("tools", [])}
        visual = {
            "slicer_observe",
            "slicer_edit",
            "slicer_batch",
            "slicer_grow",
            "slicer_view",
            "slicer_module",
            "slicer_manual",
            "slicer_case",
        }
        messages = req["messages"]
        assert "尽量使用中文回答" in messages[0]["content"] and messages[0]["role"] == "system"
        fixture_turn = next((index for index in range(len(messages) - 1, -1, -1)
                             if messages[index]["role"] == "user" and str(messages[index]["content"]).startswith("Fixture ")), None)
        if fixture_turn is not None:
            task = str(messages[fixture_turn]["content"])
            evidence = [m["content"] for m in messages[fixture_turn + 1:] if m["role"] == "tool"]
            assert b"data:image/png;base64," not in body, "Image was sent before valid consent"
            if task.startswith("Fixture library"):
                assert {"slicer_case_library", "slicer_case_save", "slicer_case_load"} <= tools
                assert "slicer_observe" not in tools
                assert "slicer_case_save" in messages[0]["content"] and "slicer_case_load" in messages[0]["content"]
                tool = "slicer_case_library"
                if not evidence:
                    args = {"action": "scene"}
                else:
                    prior = json.loads(evidence[-1])
                    if len(evidence) == 1:
                        one = next(x for x in prior["items"] if x["name"] == "Synthetic")
                        tool = "slicer_case_save"
                        args = dict(scene=prior["scene"], ids=[one["id"]], title="Agent test",
                                    labels={one["id"]: "Source"})
                    elif len(evidence) == 2:
                        assert prior["version"] == 1 and prior["kind"] == "selection"
                        assert prior["format"] == "mrb" and prior["count"] == 1
                        args = dict(action="scene")
                    elif len(evidence) == 3:
                        tool = "slicer_case_save"
                        args = dict(scene=prior["scene"], case_id=json.loads(evidence[1])["case_id"])
                    elif len(evidence) == 4:
                        assert prior["version"] == 2 and prior["kind"] == "scene"
                        assert prior["format"] == "mrb"
                        args = dict(action="list", query="Agent test")
                    elif len(evidence) == 5:
                        assert len(prior["history"]) == 2
                        first = next(x for x in prior["history"] if x["version"] == 1)
                        args = dict(action="inspect", revision=first["revision"])
                    elif len(evidence) == 6:
                        assert prior["items"][0]["label"] == "Source"
                        args = dict(action="edit", revision=prior["revision"], note="Checked")
                    elif len(evidence) == 7:
                        assert prior["note"] == "Checked"
                        tool = "slicer_case_load"
                        args = dict(revision=prior["revision"])
                    else:
                        assert prior["count"] == len(prior["loaded"]) == 1
                        assert prior["title"] == "Agent test" and prior["version"] == 1
                        assert prior["loaded"][0]["id"] != json.loads(evidence[5])["items"][0]["id"]
                        self._reply(req, None, {}, len(evidence), "Local case read back.")
                        return
                self._reply(req, tool, args, len(evidence))
                return
            if task.startswith("Fixture text"):
                if "without vision" in task or "failed revocation" in task or "text-only model" in task:
                    assert "slicer_observe" not in tools and "run_shell" in tools, tools
                else:
                    assert visual | {"run_shell", "mcp_slicer_execute_python_code"} <= tools, tools
                self._reply(req, None, {}, len(evidence), "Plain fixture answer.")
                return
            if task.startswith("Fixture decline sharing") or task.startswith("Fixture view after revocation"):
                if not evidence:
                    assert visual | {"run_shell", "mcp_slicer_execute_python_code"} <= tools, tools
                    self._reply(req, "slicer_observe", {"view": "Red"}, 0)
                else:
                    assert str(evidence[-1]).startswith("[rejected]"), evidence[-1]
                    self._reply(req, None, {}, len(evidence), "View sharing was declined.")
                return
        assert visual | {"run_shell", "mcp_slicer_execute_python_code"} <= tools, tools
        evidence = [m["content"] for m in messages if m["role"] == "tool"]
        checking_book = "--cases" in sys.argv
        reference = checking_book or "--manual" in sys.argv
        if reference and evidence:
            assert "KEEP_SELECTED_ISLAND" in evidence[0] and "KEEP_LARGEST_ISLAND" in evidence[0]
            if len(evidence) == 1:
                assert b"data:image/png;base64," not in body
            else:
                capture = json.loads(evidence[1])["image"]["capture"]
                assert capture["view"] == ("case-reference" if checking_book else "manual-reference")
                assert "frame" not in capture
                if len(evidence) == 2:
                    assert b"data:image/png;base64," in body
                elif len(evidence) == 3:
                    assert body.count(b"data:image/png;base64,") == 1
                evidence = evidence[2:]
        requests = [m for m in messages if m["role"] == "tool"]
        assert "one high-confidence point" in messages[0]["content"]
        if "--grow" in sys.argv:
            if not evidence:
                name, args = "slicer_observe", {"view": "Red"}
            else:
                capture = json.loads(evidence[-1])["image"]["capture"]
                assert b"data:image/png;base64," in body
                if len(evidence) == 1:
                    assert "source_bounds_xy" in capture
                    name, args = "slicer_grow", dict(
                        frame=capture["frame"], stage="preview", foreground=[[[420, 400]]],
                        background=[[[255, 360]], [[560, 440]], [[420, 180]], [[420, 645]]])
                elif len(evidence) == 2:
                    assert not capture["committed"] and not capture["draft"]
                    name, args = "slicer_grow", dict(frame=capture["frame"], stage="apply")
                else:
                    assert capture["committed"] and capture["verified"] and capture["undo_steps"] == 1
                    name = None
        elif "--hybrid" in sys.argv:
            assert "sa.segment_editor" in messages[0]["content"]
            if not evidence:
                name, args = "slicer_observe", {"view": "Red"}
            elif len(evidence) == 1:
                assert b"data:image/png;base64," in body
                name, args = "run_shell", {"command": "printf hybrid_probe"}
            elif len(evidence) == 2:
                assert "hybrid_probe" in evidence[-1]
                frame = json.loads(evidence[0])["image"]["capture"]["frame"]
                steps = (".threshold(350,4000)" if "--ct" in sys.argv else
                         ".threshold(8,9).keep_selected_island(430,420)")
                code = ("from DMRIAgentLib import slicer_agent as sa\n"
                        f"__execResult = sa.segment_editor({frame!r}){steps}.show_3d(0.8).apply()")
                name, args = "mcp_slicer_execute_python_code", {"code": code, "preview": "Red"}
            elif len(evidence) == 3:
                assert b"data:image/png;base64," in body
                capture = json.loads(evidence[-1])["image"]["capture"]
                receipt = capture["python"]
                assert receipt.get("ok") and receipt["result"].get("verified"), str(receipt.get("detail"))[:400]
                frame = capture["frame"]
                name, args = "slicer_batch", {"frame": frame, "steps": [
                    {"action": "polygon", "points": [[490, 540], [530, 540], [520, 600], [480, 600]]}
                ]}
            else:
                assert b"data:image/png;base64," in body
                result = json.loads(evidence[-1])["image"]["capture"]
                assert result.get("verified") and result["undo_steps"] == 2
                name = None
        elif checking_book and len(requests) < 2:
            name = "slicer_case"
            args = {"figure": "2-4-17"} if requests else {"section": "2.4.4"}
        elif "--manual" in sys.argv and len(requests) < 2:
            name = "slicer_manual"
            args = {"figure": "islands"} if requests else {"module": "SegmentEditor", "section": "Islands"}
        elif evidence and evidence[-1].startswith("[error]"):
            print("Panel tool failure", evidence[-1][:200], flush=True)
            name = None
        elif "--ich" in sys.argv:
            # In hybrid sessions the backend appends its turn controls to the exact request.
            from backend.request_controls import controlled_user_prompt
            prompt = "从CT重建出颅骨和血肿"
            expected = (prompt, controlled_user_prompt(prompt, "hybrid", []))
            assert any(m["role"] == "user" and m["content"] in expected for m in messages)
            modules = [
                {"module": "Volumes"},
                {"module": "SegmentEditor", "target": "skull"},
                {"module": "SegmentEditor", "target": "hematoma_candidate"},
                {"module": "SegmentStatistics"},
            ]
            step = len(evidence) // 2
            if len(evidence) % 2 == 0:
                name, args = "slicer_observe", {"view": "Red" if step < len(modules) else "3D"}
            elif step < len(modules):
                assert b"data:image/png;base64," in body
                frame = json.loads(evidence[-1])["image"]["capture"]["frame"]
                name, args = "slicer_module", {"frame": frame, **modules[step]}
            else:
                assert json.loads(evidence[-2])["measurements"]["hematoma_candidate"]["mask_ml"] > 0
                name = None
        elif not evidence:
            name, args = "slicer_observe", {"view": "Red"}
        elif len(evidence) in {1, 3}:
            assert b"data:image/png;base64," in body
            frame = re.search(r'"frame"\s*:\s*"([a-f0-9]+)"', evidence[-1]).group(1)
            name, args = "slicer_edit", {"frame": frame, "action": "threshold", "low": 8, "high": 9}
            if "--ct" in sys.argv:
                args.update(low=350, high=4000)
            if len(evidence) == 3:
                args = {
                    "frame": frame,
                    "action": "paint",
                    "start": [500, 500],
                    "end": [515, 500],
                    "radius_mm": 2,
                }
        elif len(evidence) == 2:
            assert json.loads(evidence[-1])["verified"]
            name, args = "slicer_observe", {"view": "Red"}
        else:
            assert json.loads(evidence[-1])["verified"]
            name = None
        self._reply(req, name, args if name else {}, len(requests))

    def _reply(self, req, name, args, request_count, text="Draft verified."):
        delta = {"role": "assistant"}
        if name:
            delta["tool_calls"] = [
                dict(
                    index=0,
                    id=f"test_{name}_{request_count}",
                    type="function",
                    function={"name": name, "arguments": json.dumps(args)},
                )
            ]
        else:
            delta["content"] = text
        response = dict(
            id="local",
            object="chat.completion.chunk",
            created=1,
            model=req["model"],
            choices=[dict(index=0, delta=delta, finish_reason="tool_calls" if name else "stop")],
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(("data: " + json.dumps(response) + "\n\ndata: [DONE]\n\n").encode())


def main():
    with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(("127.0.0.1", 0), Model) as model:
        threading.Thread(target=model.serve_forever, daemon=True).start()
        cmd, env = preview(Path(home))
        env['SLICER_AGENT_CASES_DIR'] = str(Path(home) / 'cases')
        if "--library" in sys.argv:
            env.update(SLICER_AGENT_LIBRARY_TEST="1")
        if "--grow" in sys.argv:
            env.update(SLICER_AGENT_GROW_TEST="1")
        if "--hybrid" in sys.argv:
            env.update(SLICER_AGENT_HYBRID_TEST="1")
        if "--ct" in sys.argv:
            env.update(SLICER_AGENT_SAMPLE="CTBrain")
        if "--ich" in sys.argv:
            env.update(SLICER_AGENT_SAMPLE="ICH-ADAPT2")
        config = json.loads((ROOT / "config/models.json").read_text())
        profile = config["profiles"]["deepseek"]
        profile.update(
            base_url=f"http://127.0.0.1:{model.server_port}/v1",
            image_input=True,
            api_key_env="SLICER_FIXTURE_KEY",
            label="Local fixture",
        )
        path = Path(home) / "models.json"
        path.write_text(json.dumps(config))
        env.update(
            DMRI_MODEL_CONFIG=str(path), SLICER_FIXTURE_KEY="local-fixture", SLICER_AGENT_PANEL_TEST="1"
        )
        cmd.extend(
            ["--testing", "--no-splash", "--python-script", str(ROOT / "tests/slicer_computer_probe.py")]
        )
        try:
            subprocess.run(cmd, env=env, check=True, timeout=90)
        finally:
            model.shutdown()


if __name__ == "__main__":
    main()
