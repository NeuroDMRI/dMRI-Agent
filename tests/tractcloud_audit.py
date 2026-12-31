"""Independent geometric audit of exported fibers against the public diffusion sample.

From the checkout, with numpy, vtk, pynrrd and matplotlib installed, run
    python tests/tractcloud_audit.py --left result.vtp --right control.vtp --out audit
Omit --right for a left-only audit. Use --left-space RAS or --right-space LPS
only when the source is known and the VTP SPACE field is missing. Both inputs
must already be in the sample's physical space. No anatomical ground truth is
available. This script never invokes a model, imports the classifier or edits a scene.
"""

import argparse
import hashlib
import json
from pathlib import Path

import nrrd
import numpy as np
from vtkmodules.vtkIOXML import vtkXMLPolyDataReader
from vtkmodules.util.numpy_support import vtk_to_numpy

DATA = Path(__file__).resolve().parents[1] / ".cache/book-audit/diffusion"
COLORS = {"left": "#FFB750", "right": "#53E5EB"}
MARGIN = 1.5  # One reference voxel
SLAB = 4.5  # Half-thickness of the displayed neighborhood in mm


def read_volume(filename):
    """Convert axis-aligned ijk arrays to increasing R, A, S coordinates."""
    data, head = nrrd.read(str(DATA / filename), index_order="F")
    sign = {
        "right-anterior-superior": [1, 1, 1],
        "left-posterior-superior": [-1, -1, 1],
    }[head["space"]]
    basis = np.asarray(head["space directions"]) * sign
    origin = np.asarray(head["space origin"]) * sign
    step = basis.diagonal()
    if data.ndim != 3 or not np.allclose(basis, np.diag(step)) or (step == 0).any():
        raise ValueError("Expected the unmodified axis-aligned book sample")
    axes = []
    for dim, n in enumerate(data.shape):
        grid = origin[dim] + np.arange(n) * step[dim]
        if step[dim] < 0:
            data = np.flip(data, axis=dim)
            grid = grid[::-1]
        axes.append(grid)
    return data, axes


def reflection_plane(mask, x):
    """Exhaustively maximize whole-mask mirror Dice over half-voxel planes."""
    brain_size = np.count_nonzero(mask)
    if not brain_size:
        raise ValueError("Empty brain mask")
    scores = []
    for two_i in range(2 * len(x) - 1):
        overlap = mask[max(0, two_i + 1 - len(x)) : two_i + 1]
        scores.append(np.count_nonzero(overlap & overlap[::-1]) / brain_size)
    index = np.argmax(scores)
    plane = x[0] + 0.5 * index * (x[1] - x[0])
    return float(plane), float(scores[index])


def read_lines(path, explicit):
    reader = vtkXMLPolyDataReader()
    reader.SetFileName(str(path))
    reader.Update()
    poly = reader.GetOutput()
    if reader.GetErrorCode() or poly.GetNumberOfLines() < 1:
        raise ValueError(f"Unreadable or empty bundle: {path.name}")
    field = poly.GetFieldData().GetAbstractArray("SPACE")
    declared = None
    if field is not None:
        if not field.IsA("vtkStringArray") or field.GetNumberOfTuples() != 1:
            raise ValueError("Invalid SPACE metadata")
        declared = field.GetValue(0).strip().upper()
        if explicit and explicit != declared:
            raise ValueError("SPACE conflicts with the explicit coordinate system")
    space = declared if declared is not None else explicit
    if space not in ("RAS", "LPS"):
        raise ValueError(f"{path.name} requires unambiguous RAS or LPS coordinates")
    points = vtk_to_numpy(poly.GetPoints().GetData()).astype(np.float64)
    if space == "LPS":
        points[:, :2] *= -1
    offsets = vtk_to_numpy(poly.GetLines().GetOffsetsArray())
    ids = vtk_to_numpy(poly.GetLines().GetConnectivityArray())
    if (
        offsets[0]
        or offsets[-1] != len(ids)
        or np.any(np.diff(offsets) < 2)
        or ids.min() < 0
        or ids.max() >= len(points)
        or not np.isfinite(points).all()
    ):
        raise ValueError("Malformed streamline geometry")
    lines = [points[ids[i:j]] for i, j in zip(offsets[:-1], offsets[1:])]
    return lines, {
        "file": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "space": space,
        "space_source": "VTP" if declared else "explicit",
    }


def sample_line(line):
    length = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    if not 0 < length[-1] < 10_000:
        raise ValueError("Degenerate fiber or invalid spatial units")
    t = np.linspace(0, length[-1], int(np.ceil(length[-1] / 0.5)) + 1)
    return np.column_stack([np.interp(t, length, col) for col in line.T]), float(
        length[-1]
    )


def check_line(index, line, side, plane, mask, axes):
    samples, length = sample_line(line)
    direction = -1 if side == "left" else 1
    dist = (samples[:, 0] - plane) * direction
    offset = (line[:, 0] - plane) * direction
    tip = int(np.argmin(offset))
    excursion = max(0.0, -float(offset[tip]))
    bottom, top = line[:, 2].min(), line[:, 2].max()
    span = float(top - bottom)
    upper = samples[:, 2] >= top - span / 3 - 1e-6
    ends = line[[0, -1]]
    endpoint = ends[ends[:, 2].argmax()]
    delta = float(direction * (endpoint[0] - plane))
    tied = abs(ends[0, 2] - ends[1, 2]) < MARGIN
    endpoint_class = (
        "uncertain"
        if tied or abs(delta) <= MARGIN
        else "expected"
        if delta > 0
        else "opposite"
    )
    upper_share = float(np.mean(dist[upper] > MARGIN)) if np.any(upper) else 0.0
    idx = np.column_stack(
        [
            np.rint((samples[:, d] - grid[0]) / (grid[1] - grid[0]))
            for d, grid in enumerate(axes)
        ]
    ).astype(int)
    valid = ((idx >= 0) & (idx < mask.shape)).all(axis=1)
    in_mask = np.count_nonzero(mask[tuple(idx[valid].T)]) / len(samples)
    return {
        "line_id": index,
        "high_endpoint_ras_mm": endpoint.round(3).tolist(),
        "high_endpoint": endpoint_class,
        "high_endpoint_tied": bool(tied),
        "upper_third_expected_fraction": round(upper_share, 5),
        "upper_third_consistent": bool(upper_share >= 0.90),
        "max_excursion_mm": round(excursion, 5),
        "excursion_ras_mm": line[tip].round(4).tolist() if excursion else None,
        "any_opposite": excursion > MARGIN,
        "in_mask_fraction": round(in_mask, 5),
        "length_mm": round(length, 2),
        "si_span_mm": round(span, 2),
        "short_or_limited_span": bool(length < 50 or span < 30),
        "side_supported": bool(
            endpoint_class == "expected" and upper_share >= 0.90 and in_mask >= 0.90
        ),
    }


def summarize(rows):
    def count(field):
        return sum(r[field] for r in rows)

    return {
        "lines": len(rows),
        "high_endpoint": {
            k: sum(r["high_endpoint"] == k for r in rows)
            for k in ("expected", "opposite", "uncertain")
        },
        "upper_third_consistent": count("upper_third_consistent"),
        "side_supported": count("side_supported"),
        "any_opposite": count("any_opposite"),
        "entered_margin_across_plane": sum(
            0 < r["max_excursion_mm"] <= MARGIN for r in rows
        ),
        "max_excursion_mm": max(r["max_excursion_mm"] for r in rows),
        "short_or_limited_span": count("short_or_limited_span"),
        "low_mask_overlap": sum(r["in_mask_fraction"] < 0.90 for r in rows),
        "median_length_mm": float(np.median([r["length_mm"] for r in rows])),
        "median_si_span_mm": float(np.median([r["si_span_mm"] for r in rows])),
    }


def clip_to_slab(line, dim, center):
    """Clip every edge independently so disjoint portions stay disjoint."""
    p, delta = line[:-1], np.diff(line, axis=0)
    start, step = p[:, dim] - center, delta[:, dim]
    moving = step != 0
    safe = np.where(moving, step, 1.0)
    a, b = (-SLAB - start) / safe, (SLAB - start) / safe
    lo = np.where(moving, np.maximum(0.0, np.minimum(a, b)), 0.0)
    hi = np.where(moving, np.minimum(1.0, np.maximum(a, b)), 1.0)
    keep = (hi > lo) & (moving | (np.abs(start) <= SLAB))
    return (p[:, None, :] + np.stack([lo, hi], axis=1)[:, :, None] * delta[:, None, :])[
        keep
    ]


def render(path, volume, axes, mask, report, groups):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    ink, quiet = "#EFF6FF", "#AEC1D4"
    fig = plt.figure(figsize=(12.2, 8.6), facecolor="#0B1421")

    def text(x, y, s, size=11, color=ink, weight="normal", ha="left"):
        fig.text(x, y, s, color=color, fontsize=size, weight=weight, ha=ha, va="center")

    text(0.045, 0.943, "CST candidates  /  Laterality check", 22, weight="bold")
    text(
        0.045,
        0.901,
        "Public diffusion sample    •    Baseline MRI    •    Radiological view    •    Patient left appears on the right",
        11,
        quiet,
    )
    plane = report["midline_r_mm"]
    low, high = np.percentile(volume[mask], [0.2, 99.8])
    x = axes[0]
    report["views"] = {}
    for dim, title, vertical, x0 in [(1, "Coronal", 2, 0.045), (2, "Axial", 1, 0.515)]:
        # Select the densest overlaid slab of the requested bundle, on the actual voxel grid.
        g, y = axes[dim], axes[vertical]
        counts = np.zeros(len(g))
        for line in groups["left"]:
            samples, _ = sample_line(line)
            hist, _ = np.histogram(samples[:, dim], bins=np.r_[g - 0.75, g[-1] + 0.75])
            counts += hist / len(samples)
        k = np.convolve(counts, np.ones(7), mode="same").argmax()
        center = g[k]
        view = report["views"][title] = {"axis": "RAS"[dim], "center_mm": float(center)}
        text(x0, 0.847, title, 14, weight="bold")
        text(
            x0 + 0.44, 0.847, f"{'RAS'[dim]} = {center:+.1f} mm", 11, quiet, ha="right"
        )
        ax = fig.add_axes([x0, 0.24, 0.44, 0.579], facecolor="black")
        ax.imshow(
            np.take(volume, k, axis=dim).T,
            origin="lower",
            cmap="gray",
            vmin=low * 0.35,
            vmax=high,
            interpolation="bilinear",
            extent=(x[0] - 0.75, x[-1] + 0.75, y[0] - 0.75, y[-1] + 0.75),
        )
        ax.axvline(plane, ls=(0, (3, 5)), lw=0.9, color="#F6F8FF", alpha=0.73)
        for side, lines in groups.items():
            edges = [clip_to_slab(line, dim, center) for line in lines]
            view[side + "_visible_lines"] = sum(len(e) > 0 for e in edges)
            segs = np.concatenate(edges)[:, :, [0, vertical]]
            ax.add_collection(
                LineCollection(
                    segs,
                    colors=COLORS[side],
                    linewidths=1.45,
                    alpha=0.8,
                    capstyle="round",
                )
            )
        ax.set(xlim=(95, -95), ylim=(-88, 88), xticks=[], yticks=[])
        for spine in ax.spines.values():
            spine.set_color("#263649")
        for xx, yy, label in [
            (0.045, 0.5, "R"),
            (0.955, 0.5, "L"),
            (0.5, 0.952, "S" if dim == 1 else "A"),
            (0.5, 0.048, "I" if dim == 1 else "P"),
        ]:
            ax.text(
                xx,
                yy,
                label,
                ha="center",
                va="center",
                transform=ax.transAxes,
                color=ink,
                size=12,
                weight="bold",
                bbox=dict(facecolor="#0B1421", edgecolor="none", pad=3),
            )
    for pos, (side, bundle) in enumerate(report["bundles"].items()):
        summary = bundle["summary"]
        y0 = 0.202 - 0.043 * pos
        text(
            0.045,
            y0,
            "●  " + ("Left output" if side == "left" else "Right control"),
            12,
            COLORS[side],
            weight="bold",
        )
        text(0.215, y0, f"{summary['lines']} lines", 11)
        text(
            0.355,
            y0,
            f"{summary['high_endpoint']['expected']} high endpoints on {side}",
            11,
        )
        text(0.645, y0, f"{summary['side_supported']} pass side check", 11)
        text(
            0.955,
            y0,
            f"{summary['short_or_limited_span']} short / low span",
            11,
            quiet,
            ha="right",
        )
    text(
        0.045,
        0.094,
        f"Dashed midline  R = {plane:+.2f} mm    /    Mirrored mask Dice  {report['mirror_dice']:.3f}    /    Lines clipped to ±{SLAB:g} mm of each slice",
        10.5,
        quiet,
    )
    text(
        0.045,
        0.051,
        "Geometric audit only. Streamline continuity and anatomical CST identity require separate review.",
        10.5,
        quiet,
    )
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in COLORS:
        parser.add_argument(f"--{side}", type=Path, required=side == "left")
        parser.add_argument(f"--{side}-space", type=str.upper, choices=("RAS", "LPS"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    volume, axes = read_volume("Baseline.nrrd")
    raw, mask_axes = read_volume("BrainMask.nrrd")
    if volume.shape != raw.shape or any(
        not np.allclose(a, b) or not np.allclose(np.diff(a), 1.5)
        for a, b in zip(axes, mask_axes)
    ):
        raise ValueError("Public sample grids do not match")
    mask = raw != 0
    plane, dice = reflection_plane(mask, axes[0])
    if dice < 0.90:
        raise ValueError("Insufficient mirror agreement for this public sample")
    report = {
        "method": "Whole-mask mirror Dice, independent half-voxel grid search in RAS.",
        "midline_r_mm": plane,
        "mirror_dice": round(dice, 6),
        "margin_mm": MARGIN,
        "slab_half_thickness_mm": SLAB,
        "side_criteria": "Higher endpoint beyond margin, endpoint S separation >=1.5 mm, at least 90% of superior third by S extent beyond margin on requested side, at least 90% inside brain mask. Arc samples every <=0.5 mm.",
        "flags": "Any opposite point beyond 1.5 mm. Short or limited span flags arc <50 mm or superior-inferior span <30 mm. These are descriptive review thresholds. No CST reference annotation.",
        "bundles": {},
    }
    groups = {}
    for side in COLORS:
        if path := getattr(args, side):
            lines, meta = read_lines(path, getattr(args, side + "_space"))
            groups[side] = lines
            rows = [
                check_line(i, line, side, plane, mask, axes)
                for i, line in enumerate(lines)
            ]
            meta.update(summary=summarize(rows), lines=rows)
            report["bundles"][side] = meta
    args.out.mkdir(parents=True, exist_ok=True)
    render(args.out / "laterality.png", volume, axes, mask, report, groups)
    (args.out / "laterality.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    print(json.dumps({s: b["summary"] for s, b in report["bundles"].items()}, indent=2))


if __name__ == "__main__":
    main()
