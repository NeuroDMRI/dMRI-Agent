"""Optional CPU environment. Invoke explicitly with python -m backend.tractcloud_setup."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import venv

from backend.platform import state_home
from backend.tractcloud_tool import ASSETS, BUNDLES, _runtime
from backend.tractcloud_worker import SOURCE_REVISION

RELEASE = "https://github.com/SlicerDMRI/TractCloud/releases/download/v1.0.0"
DIGESTS = {
    "TrainedModel": "973911c073349f8b121ef67a4d378af17e7f7252883bed37588cec8ffa7c3a7d",
    "TrainData_800clu800ol": "72d70d4cf7a465a824ff421f7df29ef9116ab2c890ad428d312f020704cdfac7",
}


def prepare_data(target, archives):
    """Read only the three pinned assets, never extract arbitrary archive members."""
    for folder, digest in DIGESTS.items():
        name = folder + ".tar.gz"
        source = archives / name
        if not source.exists():
            with (
                urllib.request.urlopen(f"{RELEASE}/{name}", timeout=90) as reply,
                source.open("xb") as output,
            ):
                shutil.copyfileobj(reply, output)
        with source.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise ValueError("Archive hash mismatch: " + name)
        with tarfile.open(source, "r:gz") as archive:
            for item in archive:
                key = item.name.removeprefix("./")
                if key not in ASSETS or not key.startswith(folder + "/"):
                    continue
                if not item.isfile() or item.size > 12_000_000:
                    raise ValueError("Unexpected member: " + key)
                data = archive.extractfile(item).read()
                if hashlib.sha256(data).hexdigest() != ASSETS[key]:
                    raise ValueError("Asset hash mismatch: " + key)
                dest = target / key
                dest.parent.mkdir(exist_ok=True, parents=True)
                with dest.open("xb") as output:
                    output.write(data)
    if not all((target / key).is_file() for key in ASSETS):
        raise ValueError("TractCloud data incomplete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install",
        action="store_true",
        help="Download pinned model assets and install a dedicated CPU environment",
    )
    args = parser.parse_args()
    if args.install:
        root = Path(
            os.getenv("SLICERAGENT_TRACTCLOUD_HOME") or state_home() / "tractcloud-cpu"
        )
        if not root.is_absolute() or root.exists() or root.is_symlink():
            parser.error(
                "Choose a new absolute SLICERAGENT_TRACTCLOUD_HOME. Existing directories are never replaced."
            )
        root.mkdir(mode=0o700, parents=True)
        try:
            venv.create(root, with_pip=True)
            python = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            pip = [str(python), "-m", "pip", "--disable-pip-version-check", "install"]
            if sys.platform == "darwin":
                subprocess.run([*pip, "torch==2.8.0"], check=True)
            else:
                subprocess.run(
                    [
                        *pip,
                        "--index-url",
                        "https://download.pytorch.org/whl/cpu",
                        "torch==2.8.0",
                    ],
                    check=True,
                )
            subprocess.run(
                [
                    *pip,
                    "numpy==1.26.4",
                    "vtk==9.3.1",
                    f"https://github.com/SlicerDMRI/TractCloud/archive/{SOURCE_REVISION}.zip",
                ],
                check=True,
            )
            with tempfile.TemporaryDirectory() as downloads:
                prepare_data(root / "data", Path(downloads))
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise
    python = _runtime()
    subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "from importlib.util import find_spec; import sys; "
            "from tractcloud.tract_mapping import TRACT_NAMES; "
            "sys.exit(0 if set(sys.argv[1:]) == set(TRACT_NAMES) - {'Other'} and "
            "all(find_spec(k) for k in ('torch', 'vtk', 'numpy')) else 1)",
            *sorted(BUNDLES),
        ],
        check=True,
    )
    print("CPU worker packages found and model assets verified.")


if __name__ == "__main__":
    main()
