"""Real SlicerAgent + DeepSeek natural-language case save/restore regression.

Use --live to contact the configured DeepSeek endpoint. Only public CT metadata and text
are exposed to the model. The isolated Slicer child owns all test case data.
"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from backend.service.scene_auth import derive_scene_auth_token
from backend.model_config import ModelConfig, profile_environment

TITLE = "回读测试-072"
PROMPTS = [
    "请把我现在这个完整场景保存到病例库，病例名叫“回读测试-072”。",
    "现在只挑颅骨重建和血肿候选区这两个结果，给刚才那个病例保存一个新版本。原始CT和其他重建都不要。",
    "我已清空场景。请从病例库加载“回读测试-072”的第一版。",
    "我又清空了场景。这次请加载同一个病例的第二版。",
]


def fresh_env():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LLM_", "DMRI_", "MRI_AGENT_", "SLICER_AGENT_", "MCP_", "LANGCHAIN_", "LANGSMITH_", "CASE_TEST_")
        )
        and not k.endswith(("_API_KEY", "_TOKEN"))
    }


def stop(proc):
    if proc.poll() is None:
        try:
            proc.wait(timeout=16)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=10)


def send_scene(path, label):
    tmp = path / "command.tmp"
    tmp.write_text(label)
    tmp.rename(path / "command")


def read_scene(path, proc, label):
    if label != "ready":
        send_scene(path, label)
    deadline = time.monotonic() + 100
    answer = path / (label + ".json")
    while not answer.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("Slicer did not return " + label)
        time.sleep(0.15)
    msg = json.loads(answer.read_text())
    if "error" in msg:
        raise RuntimeError("Slicer check failed: " + label)
    print(label, msg.get("result", msg).get("failed", msg.get("remaining", 0)), flush=True)
    return msg


@contextmanager
def native(path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    secret = secrets.token_hex(32)
    session = secrets.token_hex(10)
    env = fresh_env()
    env.update(
        CASE_TEST_ROOT=str(ROOT),
        CASE_TEST_RUN=str(path),
        CASE_TEST_PORT=str(port),
        CASE_TEST_TOKEN=derive_scene_auth_token(secret, session),
        SLICER_AGENT_CASES_DIR=str(path / "cases"),
        DMRI_STATE_HOME=str(path / "slicer-state"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    cmd = [
        os.getenv("SLICER_EXE", "/Applications/Slicer.app/Contents/MacOS/Slicer"),
        "--testing",
        "--ignore-slicerrc",
        "--disable-settings",
        "--no-splash",
        "--python-script",
        str(HERE / "case_live_scene.py"),
    ]
    with (path / "slicer.log").open("w") as log:
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            baseline = read_scene(path, proc, "ready")
            assert baseline["result"]["pass"] and not baseline["history"]
            print("Native controls ready", baseline["result"]["metrics"], flush=True)
            yield proc, secret, session, port
        finally:
            if proc.poll() is None:
                send_scene(path, "exit")
            stop(proc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--out", type=Path, required=True, help="New, private results folder")
    args = parser.parse_args()
    path = args.out.expanduser().resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    with native(path) as connection:
        if args.live:
            exercise(path, *connection)
        else:
            print("Baseline only. Use --live for the model run.", flush=True)


def exercise(path, proc, secret, session, port):
    config = ModelConfig.load()
    profile = config.select("deepseek")
    if profile.base_url.rstrip("/") != "https://api.deepseek.com":
        raise RuntimeError("Use the official DeepSeek profile for this test")
    local = profile_environment("deepseek", config=config)
    if not local.get("LLM_API_KEY"):
        raise RuntimeError("Missing configured DeepSeek credential")
    workspace = path / "workspace"
    workspace.mkdir()
    env = fresh_env()
    env.update(local)
    env.update(
        PYTHONPATH=str(ROOT),
        PYTHONDONTWRITEBYTECODE="1",
        LOG_SESSION_ID=session,
        DMRI_SERVICE_TOKEN=secret,
        DMRI_STATE_HOME=str(path / "agent-state"),
        DMRI_LOG_ROOT=str(path / "logs"),
        DMRI_DEFAULT_WORKSPACE=str(workspace),
        MCP_SLICER_WEB_SERVER_URL=f"http://127.0.0.1:{port}/slicer",
        DMRI_WORK_MODE="single",
        DMRI_VISION_ENABLED="0",
        AUTO_APPROVE_TOOLS="0",
        LLM_TIMEOUT_SECONDS="78",
        LLM_STREAM_RETRY_LIMIT="0",
        NO_PROXY="localhost,127.0.0.1",
        no_proxy="localhost,127.0.0.1",
    )
    print("Live:", profile.model, profile.base_url, flush=True)
    report = dict(model=profile.model, endpoint=profile.base_url, turns=[])
    out = path / "dialogue.json"

    def safe(s):
        return str(s).replace(local["LLM_API_KEY"], "[hidden]").replace(secret, "[hidden]")

    def save():
        out.write_text(safe(json.dumps(report, ensure_ascii=False, indent=2)), encoding="utf-8")

    cmd = [sys.executable, "-B", "-m", "backend.agent_server"]
    with (path / "backend-stderr.log").open("w") as err:
        agent = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        q = queue.Queue()

        def listen():
            for line in agent.stdout:
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        q.put(event)
                except ValueError:
                    pass
            q.put(None)

        threading.Thread(target=listen, daemon=True).start()

        def send(payload):
            agent.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            agent.stdin.flush()

        try:
            for step, prompt in enumerate(PROMPTS, 1):
                if step >= 3:
                    read_scene(path, proc, "clear" + str(step - 2))
                print(f"Turn {step} | {prompt}", flush=True)
                turn = dict(user=prompt, tools=[], messages=[])
                report["turns"].append(turn)
                save()
                start = time.monotonic()
                send(
                    dict(
                        type="user_input",
                        text=prompt,
                        mode="execute",
                        response_language="zh-CN",
                        work_mode="single",
                        vision_enabled=False,
                        turn_id=f"check-{step}",
                    )
                )
                count = 0
                while True:
                    if time.monotonic() - start > 225:
                        raise TimeoutError("Agent turn timed out")
                    event = q.get(timeout=112)
                    if event is None:
                        raise RuntimeError("Agent process ended")
                    kind = event.get("type")
                    val = event.get("value")
                    if kind == "tool_call_request":
                        name = val["name"]
                        args = val["args"]
                        # The model gets the project's standard text tools. No selected ID, token,
                        # version or correction is supplied by the driver. Bound approvals to this test.
                        operation = args.get("action") if name == "slicer_case_library" else name
                        allowed = operation in ("scene", "list", "inspect", "mcp_slicer_list_nodes")
                        if operation in ("save", "slicer_case_save", "load", "slicer_case_load"):
                            allowed = (operation in ("save", "slicer_case_save")) == (step < 3) and count == 0
                        print(" approve" if allowed else " decline", name, safe(operation), flush=True)
                        send(dict(type="tool_call_response", callId=val["callId"], approved=allowed))
                        if not allowed:
                            turn.setdefault("declined", []).append(name)
                    elif kind == "tool_call_start":
                        if len(turn["tools"]) >= 12:
                            raise RuntimeError("Unexpected repeated tool calls")
                        name = val["name"]
                        entry = dict(
                            tool=name,
                            args=val["args"] if name.startswith("slicer_case_") else {},
                            callId=val["callId"],
                        )
                        turn["tools"].append(entry)
                        print(" start", name, safe(entry["args"])[:320], flush=True)
                    elif kind == "tool_call_response":
                        output = val.get("output", "")
                        entry = next((r for r in turn["tools"] if r["callId"] == val["callId"]), None)
                        if entry:
                            if entry["tool"].startswith("slicer_case_"):
                                try:
                                    payload = json.loads(output)
                                    entry["output"] = payload
                                    if "revision" in payload and (
                                        entry["tool"] in ("slicer_case_save", "slicer_case_load")
                                        or entry["args"].get("action") in ("save", "load")
                                    ):
                                        count += 1
                                        print(
                                            " receipt",
                                            payload.get("version"),
                                            payload.get("kind"),
                                            payload.get("count"),
                                            flush=True,
                                        )
                                except ValueError:
                                    entry["error"] = safe(output[:300])
                                    print(" result", entry["error"], flush=True)
                        save()
                    elif kind in ("user_input_request", "request_user_input"):
                        turn["clarification"] = val
                        save()
                        raise RuntimeError("Model requested additional input")
                    elif kind == "content":
                        turn["messages"].append(safe(val))
                        print(" model", safe(val)[:380], flush=True)
                    elif kind == "usage":
                        turn["usage"] = val
                    elif kind == "error":
                        turn["error"] = safe(val)[:400]
                        save()
                        raise RuntimeError("Agent error: " + turn["error"])
                    elif kind == "finished":
                        turn["status"] = val
                        turn["seconds"] = round(time.monotonic() - start, 2)
                        save()
                        break
                label = ("saved" + str(step)) if step < 3 else ("loaded" + str(step - 2))
                snapshot = read_scene(path, proc, label)
                history = snapshot["history"]
                print(
                    " history", [(r["version"], r["kind"], len(r["manifest"])) for r in history], flush=True
                )
                if count != 1:
                    raise AssertionError("Expected one confirmed save/load, received " + str(count))
                if step < 3:
                    assert len(history) == step and len({r["case_id"] for r in history}) == 1
                    assert history[0]["title"] == TITLE and history[0]["version"] == step
                if step == 2:
                    assert all(r["files"] == ["scene.mrb"] for r in history)
                    assert history[0]["kind"] == "selection" and history[1]["kind"] == "scene"
                if step >= 3:
                    print(" comparison", snapshot["result"]["metrics"], flush=True)
            results = [
                json.loads((path / (label + ".json")).read_text())
                for label in ("saved1", "saved2", "loaded1", "loaded2")
            ]
            report["passed"] = all(r["result"]["pass"] for r in results)
            save()
            if not report["passed"]:
                raise AssertionError("Detected scene differences")
            print("PASS real natural-language model and independent Slicer comparisons", flush=True)
        finally:
            save()
            if agent.poll() is None:
                try:
                    send({"type": "shutdown"})
                    agent.stdin.close()
                except BrokenPipeError:
                    pass
            stop(agent)


if __name__ == "__main__":
    main()
