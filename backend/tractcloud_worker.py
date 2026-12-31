"""Isolated CPU worker. Called by tractcloud_tool, never imported into Slicer."""

import json
import os
from pathlib import Path
import platform
import sys
import time

SOURCE_REVISION = "94de6275d07d7b5eeb50e4cd4d6e85fde29d5fb0"
SEED = 2026


def classify(poly, data, times):
    """Use the pinned inference primitives with upstream CLI defaults, offline."""
    import numpy as np
    import torch
    from tractcloud.inference import (
        RealDataDataset,
        center_tractography,
        extract_ras_features,
        load_model,
        run_inference,
    )
    from tractcloud.tract_mapping import cluster2tract_label

    start = time.perf_counter()
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    device = torch.device("cpu")
    model, _ = load_model(
        str(data / "TrainedModel/best_tract_f1_model.pth"),
        str(data / "TrainedModel/cli_args.txt"),
        device,
        k_override=20,
        k_global_override=80,
    )
    if any(p.device.type != "cpu" for p in model.parameters()):
        raise RuntimeError("CPU-only inference required")
    center = np.load(
        data / "TrainData_800clu800ol/HCP_mass_center.npy", allow_pickle=False
    )
    times["load_weights"] = round(time.perf_counter() - start, 4)
    start = time.perf_counter()
    features = extract_ras_features(poly, num_points=15)
    xyz = center_tractography(features, center)
    if not np.isfinite(xyz).all():
        raise ValueError("Invalid world coordinates or model center")
    times["features"] = round(time.perf_counter() - start, 4)
    start = time.perf_counter()
    samples = RealDataDataset(xyz, k=20, k_global=80, k_ds_rate=0.1)
    batches = torch.utils.data.DataLoader(
        samples, batch_size=128, shuffle=False, num_workers=0
    )
    times["neighbours"] = round(time.perf_counter() - start, 4)
    start = time.perf_counter()
    predictions = run_inference(model, batches, samples.global_feat, 1600, device)
    labels = cluster2tract_label(predictions)
    times["inference"] = round(time.perf_counter() - start, 4)
    if len(labels) != poly.GetNumberOfLines():
        raise ValueError("Incomplete model predictions")
    return labels


def run(work, bundle, side):
    start = time.perf_counter()
    import numpy as np
    from tractcloud.tract_mapping import TRACT_NAMES
    import vtkmodules
    from vtkmodules.vtkIOXML import vtkXMLPolyDataReader
    from vtkmodules.util.numpy_support import vtk_to_numpy

    # The pinned TractCloud inference module imports vtk for vtk.util.numpy_support.
    # On VTK 9 its array path only needs vtkmodules. Keep the compatibility alias
    # in this short-lived interpreter, without loading every VTK rendering library.
    sys.modules.setdefault("vtk", vtkmodules)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from tract_laterality import split_sides

    label_path = work / "labels.bin"
    cached = label_path.is_file()
    if not cached:
        import torch

        torch.set_num_threads(min(os.cpu_count() or 1, 4))
        torch.set_num_interop_threads(1)
    times = {"imports": round(time.perf_counter() - start, 4)}
    if bundle not in TRACT_NAMES or bundle == "Other":
        raise ValueError("Unsupported TractCloud bundle abbreviation")
    if side not in ("left", "right", "both") or (side != "both" and bundle != "CST"):
        raise ValueError("Single-side filtering is currently validated only for CST")
    reader = vtkXMLPolyDataReader()
    reader.SetFileName(str(work / "world.vtp"))
    reader.Update()
    poly = reader.GetOutput()
    space = poly.GetFieldData().GetAbstractArray("SPACE")
    if (
        reader.GetErrorCode()
        or not space
        or space.GetNumberOfValues() != 1
        or space.GetValue(0) != "RAS"
    ):
        raise ValueError("Expected patient RAS world geometry")
    n = poly.GetNumberOfLines()
    if n < 200:
        raise ValueError(
            "Expected a whole-brain tractogram with at least 200 streamlines"
        )
    offsets = vtk_to_numpy(poly.GetLines().GetOffsetsArray())
    ids = vtk_to_numpy(poly.GetLines().GetConnectivityArray())
    points = vtk_to_numpy(poly.GetPoints().GetData())
    if (
        np.any(np.diff(offsets) < 2)
        or offsets[-1] != len(ids)
        or ids.min() < 0
        or ids.max() >= len(points)
        or not np.isfinite(points).all()
    ):
        raise ValueError("Invalid streamline geometry")
    if cached:
        labels = np.fromfile(label_path, dtype=np.uint8, count=n + 1)
        times["inference"] = 0.0
    else:
        labels = classify(poly, Path(sys.prefix) / "data", times)
    if (
        labels.shape != (n,)
        or labels.dtype.kind not in "iu"
        or labels.min() < 0
        or labels.max() >= len(TRACT_NAMES)
    ):
        raise ValueError("Invalid TractCloud label vector")
    if not cached:
        labels.astype(np.uint8).tofile(label_path)
    indices = np.flatnonzero(labels == TRACT_NAMES.index(bundle))
    result = dict(
        method="TractCloud",
        revision=SOURCE_REVISION,
        device="cpu",
        architecture=platform.machine(),
        classification_cached=cached,
        torch=None if cached else torch.__version__,
        threads=0 if cached else torch.get_num_threads(),
        seed=SEED,
        batch_size=128,
        input_lines=n,
        bundle=bundle,
        side=side,
        classified_lines=len(indices),
        seconds=times,
    )
    start_side = time.perf_counter()
    if bundle == "CST" and len(indices):
        lines = [points[ids[offsets[i] : offsets[i + 1]]] for i in indices]
        with np.load(work / "mask.npz", allow_pickle=False) as roi:
            groups = split_sides(lines, roi["mask"], roi["affine"])
        result.update(
            midline=groups["midline"],
            sides=groups["summary"],
            uncertain_reasons=groups["uncertain_reasons"],
        )
        if side != "both":
            indices = indices[groups[side]]
    times["laterality"] = round(time.perf_counter() - start_side, 4)
    result["selected_lines"] = int(len(indices))
    np.save(work / "selected.npy", indices, allow_pickle=False)
    result["ok"] = bool(len(indices))
    if not len(indices):
        result["error"] = (
            "No candidates met the requested bundle and side. Do not substitute another side."
        )
    result["interpretation"] = (
        "Candidate streamlines from existing tractography. Anatomical review required."
    )
    return result


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    try:
        reply = run(directory, sys.argv[2], sys.argv[3])
    except (ValueError, RuntimeError, ImportError, OSError) as exc:
        reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
    (directory / "receipt.json").write_text(
        json.dumps(reply, allow_nan=False), encoding="utf-8"
    )
