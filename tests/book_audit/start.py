"""Start isolated Slicer test windows using the registered installation and active Flash profile."""

import os, socket, subprocess, sys, json
from pathlib import Path

os.umask(0o077)
src = Path(__file__).resolve().parent
cache = src.parents[1] / ".cache/book-audit"
name = sys.argv[1]
assert name.isalnum()
work = cache / "work" / name
state = cache / "state" / name
work.mkdir(mode=0o700, parents=True, exist_ok=True)
state.mkdir(mode=0o700, parents=True, exist_ok=True)
plan = json.loads((cache / (name + ".json")).read_text())
for item in plan:
    assert not (
        src.parents[1] / "dist/book-audit/runs" / item.get("id", item["case"])
    ).exists()
with socket.socket() as a, socket.socket() as b:
    for s in a, b:
        s.bind(("127.0.0.1", 0))
    p = a.getsockname()[1]
    q = b.getsockname()[1]
env = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(
        (
            "DMRI_",
            "MRI_AGENT_",
            "LANGCHAIN_",
            "LLM_",
            "MCP_",
            "LANGSMITH_",
            "SLICER_AGENT_",
        )
    )
    and not k.endswith("_API_KEY")
}
env.update(
    BOOK_RUN=name,
    DMRI_DEFAULT_WORKSPACE=str(work),
    DMRI_STATE_HOME=str(state),
    DMRI_SERVICE_PORT=str(p),
    DMRI_SLICER_SCENE_PORT=str(q),
    MCP_SLICER_WEB_SERVER_URL="http://127.0.0.1:%d/slicer" % q,
    NO_PROXY="127.0.0.1,localhost,::1",
    no_proxy="127.0.0.1,localhost,::1",
)
extra = []
if any(row.get("swiss") for row in plan):
    import tarfile, hashlib

    packages = cache / "anatomy"
    archive = packages / "swiss-34627-verified.tar.gz"
    expected = "e6b545b19ec7312de947169420c868cf3be2c8bec0f7dd1592ea6575f9fc3c17489a70349eb4f355d62fc0dd093d640c4f68287b016f552366e8ec7e867c70e0"
    if hashlib.sha512(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Unexpected SwissSkullStripper archive")
    unpacked = packages / "swiss-34627-isolated"
    (cli,) = unpacked.rglob("cli-modules")
    with tarfile.open(archive) as bundle:
        expected_files = {
            item.name: bundle.extractfile(item).read()
            for item in bundle
            if item.isfile()
        }
    for item in cli.rglob("*"):
        if item.is_symlink() or item.resolve() != item:
            raise ValueError("Unexpected link")
        if (
            item.is_file()
            and expected_files.get(str(item.relative_to(unpacked))) != item.read_bytes()
        ):
            raise ValueError("Unverified module file")
    extra = ["--additional-module-paths", str(cli)]
    env["BOOK_SWISS_CLI"] = str(cli)
with (cache / (name + ".native")).open("x") as out:
    proc = subprocess.run(
        [
            "/Applications/Slicer.app/Contents/MacOS/Slicer",
            "--no-splash",
            *extra,
            "--python-script",
            str(src / "panel.py"),
        ],
        cwd=work,
        env=env,
        stdout=out,
        stderr=subprocess.STDOUT,
    )
sys.exit(proc.returncode)
