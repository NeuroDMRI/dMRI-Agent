"""Start a source checkout in its own Slicer process without modifying an existing installation."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "slicer_extension" / "DMRIAgentSlicer"


def preview(home: Path):
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise SystemExit("Install the backend dependencies in .venv first.")
    slicer = os.environ.get("SLICER_EXE", "/Applications/Slicer.app/Contents/MacOS/Slicer")
    if not Path(slicer).is_file():
        raise SystemExit("Set SLICER_EXE to the path to the Slicer launcher.")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("DMRI_", "MRI_AGENT_", "LLM_", "MCP_", "LANGCHAIN_", "LANGSMITH_", "SLICER_AGENT_")
        )
        and not k.endswith("_API_KEY")
    }
    if os.environ.get("SLICER_AGENT_CASES_DIR"):
        env["SLICER_AGENT_CASES_DIR"] = os.environ["SLICER_AGENT_CASES_DIR"]
    workspace = home / "workspace"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    workspace.mkdir(exist_ok=True)
    with socket.socket() as service, socket.socket() as scene:
        for sock in (service, scene):
            sock.bind(("127.0.0.1", 0))
        service_port, scene_port = service.getsockname()[1], scene.getsockname()[1]
    env.update(
        XDG_CONFIG_HOME=str(home / "config"),
        SLICER_AGENT_PREFS=str(home / "preferences.ini"),
        DMRI_AGENT_APP_DIR=str(ROOT),
        DMRI_AGENT_INSTALL_CONFIG=str(home / "install.json"),
        DMRI_STATE_HOME=str(home / "state"),
        DMRI_DEFAULT_WORKSPACE=str(workspace),
        DMRI_AGENT_PYTHON=str(python),
        DMRI_SERVICE_PORT=str(service_port),
        DMRI_SLICER_SCENE_PORT=str(scene_port),
        MCP_SLICER_WEB_SERVER_URL=f"http://127.0.0.1:{scene_port}/slicer",
        DMRI_SECRETS_FILE=str(home / "config" / "secrets.json"),
        NO_PROXY="127.0.0.1,localhost,::1",
        no_proxy="127.0.0.1,localhost,::1",
    )
    return [
        slicer,
        "--ignore-slicerrc",
        "--disable-settings",
        "--additional-module-paths",
        str(MODULE),
    ], env


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    samples = parser.add_mutually_exclusive_group()
    samples.add_argument("--ct", action="store_true", help="Open the pinned Slicer CT-MR Brain sample")
    samples.add_argument("--ich", action="store_true", help="Open Slicer MONAIAuto3DSeg ICH-ADAPT2 sample")
    args = parser.parse_args()
    cmd, env = preview(Path.home() / ".sliceragent-local-preview")
    if args.ich:
        if not (ROOT / ".cache" / "ICH-ADAPT2.nii.gz").is_file():
            parser.error("Missing public sample. See COMPUTER_USE.md for the download command.")
        env["SLICER_AGENT_SAMPLE"] = "ICH-ADAPT2"
    if args.ct:
        if (ROOT / ".cache" / "CT-brain.nrrd").is_file():
            env["SLICER_AGENT_SAMPLE"] = "CTBrain"
        else:
            print("CT cache unavailable. Load CT-MR Brain in Slicer's Sample Data module.")
    sys.exit(
        subprocess.call(cmd + ["--python-script", str(ROOT / "scripts/slicer_preview_scene.py")], env=env)
    )
