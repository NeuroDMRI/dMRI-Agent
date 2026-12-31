"""Authenticated local scene -> isolated TractCloud process -> checked Slicer output."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Literal

from backend.platform import state_home
from backend.slicer_tools import _wrap_python_code_with_capture
from backend.slicer_transport import _execute_python_via_mcp

# Pinned atlas vocabulary, validated against the installed CPU worker. Reject
# unknown names before even starting DWI tracking or creating reusable inputs.
BUNDLES = frozenset(
    "AF CB EC EmC ILF IOFF MdLF SLF-I SLF-II SLF-III UF CST CR-F CR-P SF SO SP "
    "TF TO TT TP PLIC CC1 CC2 CC3 CC4 CC5 CC6 CC7 CPC ICP Intra-CBLM-I-P "
    "Intra-CBLM-PaT MCP Sup-F Sup-FP Sup-O Sup-OT Sup-P Sup-PO Sup-PT Sup-T".split()
)

ASSETS = {
    "TrainedModel/best_tract_f1_model.pth": "93b01cf532ff4e1739754866bb9d7b71c5f5dffc9e8e6d4cf95ac8c6a0431d6a",
    "TrainedModel/cli_args.txt": "fd521ca95673fb440a84c14078e287f42214975be60b7ff523e6b0df90480fda",
    "TrainData_800clu800ol/HCP_mass_center.npy": "62cbbae3dcf1c8d3792af3453c338bbce6fceed4705810a10e23b75b8d4b0fa9",
}


def _runtime():
    root = Path(
        os.getenv("SLICERAGENT_TRACTCLOUD_HOME") or state_home() / "tractcloud-cpu"
    )
    python = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if (
        not root.is_absolute()
        or not python.is_file()
        or not (root / "pyvenv.cfg").is_file()
    ):
        raise ValueError(
            "Isolated TractCloud CPU runtime not installed. No downloads attempted."
        )
    for name, expected in ASSETS.items():
        path = root / "data" / name
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise ValueError(f"Missing or invalid TractCloud asset: {name}")
    return python


def _scene(action, *args):
    # Only fixed imports and this module's own function names can be executed.
    code = (
        "from DMRIAgentLib import tract_bridge as _tc\n"
        f"__execResult = _tc.{action}(*{args!r})"
    )
    ok, payload, error, _ = _execute_python_via_mcp(
        _wrap_python_code_with_capture(code),
        timeout_sec=1200 if action == "prepare_dwi" else 90,
    )
    if not ok:
        raise RuntimeError(error or "Slicer transport failed")
    if (
        not isinstance(payload, dict)
        or not payload.get("ok")
        or not isinstance(payload.get("result"), dict)
    ):
        text = str(payload.get("error") or "") if isinstance(payload, dict) else ""
        raise RuntimeError(
            text.strip().splitlines()[-1]
            if text.strip()
            else "Unverified Slicer response"
        )
    return payload["result"]


def _classify(python, work, bundle, side):
    env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "PATH",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "TMPDIR",
            "USERPROFILE",
            "WINDIR",
            "LOCALAPPDATA",
        )
        if k in os.environ
    }
    env.update(
        CUDA_VISIBLE_DEVICES="",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="4",
        MKL_NUM_THREADS="4",
    )
    proc = subprocess.run(
        [
            str(python),
            "-I",
            "-B",
            str(Path(__file__).with_name("tractcloud_worker.py").resolve()),
            str(work),
            bundle,
            side,
        ],
        cwd=work,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=1800,
    )
    path = work / "receipt.json"
    if proc.returncode or not path.is_file():
        detail = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise RuntimeError(
            "TractCloud worker failed: "
            + (detail[-1][:220] if detail else str(proc.returncode))
        )
    return json.loads(path.read_text(encoding="utf-8"))


# One immutable vector of class IDs, in the agent process only. Never cache
# node data, geometry, hemisphere decisions, output IDs or authorization.
_last_labels = None


def _cached_classify(python, work, bundle, side, stamp):
    global _last_labels
    if not stamp.get("digest"):
        return _classify(python, work, bundle, side)
    identity = (
        os.getenv("LOG_SESSION_ID"),
        str(python),
        json.dumps(stamp, sort_keys=True),
        hashlib.sha256(
            Path(__file__).with_name("tractcloud_worker.py").read_bytes()
        ).digest(),
        tuple(ASSETS.values()),
    )
    previous = _last_labels
    path = work / "labels.bin"
    if previous is not None and previous[0] == identity:
        path.write_bytes(previous[1])
    result = _classify(python, work, bundle, side)
    if (
        not result.get("classification_cached")
        and result.get("device") == "cpu"
        and result.get("input_lines") == stamp["count"]
        and path.is_file()
        and path.stat().st_size == stamp["count"] <= 16 * 1024 * 1024
    ):
        labels = path.read_bytes()
        if labels and max(labels) <= len(BUNDLES):
            _last_labels = (identity, labels)
    return result


def _input_check(source_id, reference_id, stamp):
    # Optimistic concurrency check for a conversational follow-up, never authorization.
    identity = [os.getenv("LOG_SESSION_ID"), source_id, reference_id, stamp]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[
        :16
    ]


def _run(source_id, bundle, side, reference_id, input_check=""):
    started = time.perf_counter()
    if bundle not in BUNDLES:
        raise ValueError("Specify a valid TractCloud abbreviation")
    if side not in ("left", "right", "both") or (side != "both" and bundle != "CST"):
        raise ValueError("Unilateral separation currently supports CST only")
    if input_check and not re.fullmatch(r"[0-9a-f]{16}", input_check):
        raise ValueError("Invalid input_check. Inspect the scene before retrying.")
    if re.fullmatch(r"vtkMRMLDiffusionWeightedVolumeNode[0-9]+", source_id):
        if reference_id or input_check:
            raise ValueError(
                "For a follow-up use the returned whole-brain source_id and reference_id. "
                "A new DWI request takes neither reference_id nor input_check."
            )
        _runtime()  # No scene changes if the optional worker is unavailable.
        prep = _scene("prepare_dwi", source_id)
        ready = time.perf_counter()
        try:
            receipt = _extract(prep["source_id"], bundle, side, prep["reference_id"])
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            receipt = {"ok": False, "error": str(exc)[:400]}
        receipt["preparation"] = prep
        elapsed = receipt.setdefault("seconds", {})
        elapsed["bundle_total"] = elapsed.get("total")
        elapsed["dwi_preparation"] = round(ready - started, 4)
        elapsed["total"] = round(time.perf_counter() - started, 4)
        return receipt
    return _extract(source_id, bundle, side, reference_id, input_check)


def _extract(source_id, bundle, side, reference_id, input_check=""):
    started = time.perf_counter()
    if not re.fullmatch(r"vtkMRMLFiberBundleNode[0-9]+", source_id):
        raise ValueError(
            "Use mcp_slicer_list_nodes first. Expected an actual FiberBundle or DWI MRML ID."
        )
    if not re.fullmatch(r"vtkMRMLLabelMapVolumeNode[0-9]+", reference_id):
        raise ValueError(
            "reference_id must be the binary brain mask vtkMRMLLabelMapVolumeNode ID"
        )
    python = _runtime()
    with tempfile.TemporaryDirectory(prefix="slicer-bundle-") as folder:
        args = source_id, reference_id, folder
        stamp = _scene("snapshot", *args)
        current_check = _input_check(source_id, reference_id, stamp)
        if input_check and input_check != current_check:
            raise ValueError(
                "The prior input pair or session changed. Inspect the scene and "
                "confirm the intended inputs before retrying. Do not drop input_check."
            )
        launch = time.perf_counter()
        receipt = _cached_classify(python, Path(folder), bundle, side, stamp)
        returned = time.perf_counter()
        if not receipt.get("ok"):
            return receipt
        count = receipt.get("selected_lines")
        if (
            receipt.get("bundle") != bundle
            or receipt.get("side") != side
            or receipt.get("device") != "cpu"
            or receipt.get("input_lines") != stamp["count"]
            or type(count) is not int
            or not 0 < count <= stamp["count"]
            or (side != "both" and receipt.get("sides", {}).get(side) != count)
        ):
            raise ValueError("Inconsistent classification receipt. No scene edit made.")
        output = _scene(
            "materialize", *args, stamp, bundle, side, count, receipt.get("midline")
        )
        if not _verified_output(output, source_id, count):
            raise RuntimeError(
                "Could not verify new Slicer output. Inspect scene before retrying."
            )
        receipt.update(
            output,
            source_id=source_id,
            reference_id=reference_id,
            input_check=current_check,
        )
        receipt["seconds"].update(
            snapshot=round(launch - started, 4),
            worker=round(returned - launch, 4),
            commit=round(time.perf_counter() - returned, 4),
        )
    receipt["seconds"]["total"] = round(time.perf_counter() - started, 4)
    return receipt


def _verified_output(output, source_id, count):
    qc = output.get("readback")
    return (
        type(count) is int
        and count > 0
        and output.get("visible") is True
        and bool(output.get("node_id"))
        and output["node_id"] != source_id
        and output.get("verified_lines") == count
        and type(output.get("points")) is int
        and output["points"] > 0
        and isinstance(qc, dict)
        and qc.get("matches_selected_source_lines") is True
    )


def verified_bundle(result):
    return (
        isinstance(result, dict)
        and result.get("ok") is True
        and _verified_output(
            result, result.get("source_id"), result.get("selected_lines")
        )
    )


def bundle_for_model(output: str) -> str:
    """Keep all checks and failures. Detailed profiling stays in the tool log."""
    try:
        result = json.loads(output)
    except ValueError:
        return output
    if not verified_bundle(result):
        return output
    for field in ("revision", "architecture", "torch", "batch_size"):
        result.pop(field, None)
    if isinstance(result.get("preparation"), dict):
        result["preparation"].pop("seconds", None)
    if isinstance(result.get("seconds"), dict):
        result["seconds"] = {
            k: v
            for k, v in result["seconds"].items()
            if k in ("total", "dwi_preparation", "bundle_total", "inference")
        }
    if isinstance(result.get("midline"), dict):
        for field in ("slice_count", "row_deviation_p95_mm", "method"):
            result["midline"].pop(field, None)
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def slicer_bundle(
    source_id: str,
    bundle: str,
    side: Literal["left", "right", "both"],
    reference_id: str = "",
    input_check: str = "",
) -> str:
    """Reconstruct a named tract candidate in Slicer using local CPU TractCloud.
    For a follow-up on the same data, call directly with the previous result's source_id,
    reference_id and input_check. This revalidates the live pair before classification.
    Otherwise use one mcp_slicer_list_nodes(names) lookup for IDs. Omit input_check.
    Prefer source_id=whole-brain FiberBundle ID plus reference_id=aligned binary brain mask labelmap ID.
    With only single-shell DWI (b=1000 ±100), supply its DiffusionWeightedVolume node ID as source_id
    and omit reference_id. Automatically builds reusable brain mask and whole-brain fibers with SlicerDMRI
    (WLS, FA, 2 mm grid), then extracts the requested bundle. Use atlas abbreviation, e.g. CST for
    corticospinal tract. Patient left/right supported for CST only. Other classes require both.
    Match source and mask by reference_id and dwi_id, never by display order. A candidate is not a source.
    Reuses unchanged tracking and classification, then verifies the candidate. Report the readback directly.
    Do not repeat list/properties/Python checks unless the user needs additional evidence. No upload.
    """
    try:
        result = _run(source_id, bundle, side, reference_id, input_check)
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        result = {"ok": False, "error": str(exc)[:400]}
    return json.dumps(result, ensure_ascii=False, allow_nan=False)
