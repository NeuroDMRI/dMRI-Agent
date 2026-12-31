"""Conservative laterality check for CST candidates in aligned, verified RAS mm.

This worker cannot establish a registration or detect a globally mislabeled
header. The QC thresholds below are engineering heuristics for whole heads.
"""

from collections import Counter

import numpy as np


def _aligned_mask(mask, affine):
    """Permute voxel axes to S,A,R order, retaining the actual affine."""
    mask = np.asarray(mask)
    mat = np.asarray(affine, dtype=float)
    if (
        mask.ndim != 3
        or min(mask.shape) < 10
        or mask.dtype.kind not in "buif"
        or not np.all((mask == 0) | (mask == 1))
        or not mask.any()
    ):
        raise ValueError("Expected a nonempty 3D binary whole-brain mask")
    if (
        mat.shape != (4, 4)
        or not np.isfinite(mat).all()
        or not np.allclose(mat[3], [0, 0, 0, 1])
    ):
        raise ValueError("Expected a finite 4x4 IJK to RAS affine")
    axes = mat[:3, :3]
    indices = np.argmax(abs(axes), axis=1)
    basis = axes[:, indices]
    spacing = np.linalg.norm(basis, axis=0)
    if np.any(spacing == 0) or np.any(
        abs(np.diag(basis)) < spacing * np.cos(np.deg2rad(3))
    ):
        raise ValueError("Require an aligned, nearly cardinal RAS brain reference")
    mask = mask.astype(bool, copy=False).transpose(2 - indices[::-1])
    if mask[:, :, 0].any() or mask[:, :, -1].any():
        raise ValueError("Left or right mask boundary is clipped")
    return mask, basis, mat[:3, 3]


def _estimate_midline(mask, basis, origin):
    """Use broad rows in well-supported slices to limit inferior and edge bias."""
    width = mask.sum(axis=2)
    broad = width >= 0.55 * width.max()
    levels = broad.sum(axis=1)
    broad[levels < 0.4 * levels.max()] = False
    k, j = np.nonzero(broad)
    slices = np.unique(k)
    if (
        len(slices) < 6
        or len(k) < 60
        or np.ptp(j) < 6
        or np.ptp(k) < 6
        or width.max() < 8
    ):
        raise ValueError("Insufficient whole-brain support to estimate either side")
    i = (mask.argmax(axis=2) + mask.shape[2] - 1 - mask[:, :, ::-1].argmax(axis=2)) / 2
    centers = np.column_stack((i[k, j], j, k)) @ basis.T + origin
    r, a, s = centers.T
    slice_medians = np.asarray([np.median(r[k == z]) for z in slices])
    mid = float(np.median(slice_medians))

    # Test both AP and SI drift. Uniform translation of *both* inputs is fine.
    for coordinate in (a, s):
        low, high = np.percentile(coordinate, [25, 75])
        first, last = coordinate <= low, coordinate >= high
        drift = abs(np.median(r[last]) - np.median(r[first]))
        span = np.median(coordinate[last]) - np.median(coordinate[first])
        if span <= 0 or drift > max(2.0, 0.08 * span):
            raise ValueError(
                "Estimated midline is tilted or asymmetric. Verify alignment."
            )
    spread = float(np.percentile(abs(r - mid), 95))
    if spread > 5.0:
        raise ValueError(
            "Inconsistent midline. Verify mask completeness and alignment."
        )

    # RAS reflection is (r,a,s) -> (2*mid-r,a,s). Count overlapping foreground
    # voxels a slice at a time to bound temporary memory for dense brain masks.
    inverse_r = np.linalg.inv(basis)[:, 0]
    overlap = 0
    for z, plane in enumerate(mask):
        y, x = np.nonzero(plane)
        x_ras = origin[0] + basis[0, 0] * x + basis[0, 1] * y + basis[0, 2] * z
        reflected = np.rint(2 * (mid - x_ras)[:, None] * inverse_r).astype(np.intp)
        reflected[:, 0] += x
        reflected[:, 1] += y
        reflected[:, 2] += z
        valid = ((reflected >= 0) & (reflected < mask.shape[::-1])).all(axis=1)
        overlap += int(mask[tuple(reflected[valid, ::-1].T)].sum())
    dice = overlap / int(mask.sum())
    if dice < 0.85:
        raise ValueError(
            "Poor mirrored mask agreement. Verify the whole-brain reference."
        )
    return {
        "method": "median of broad-row centers per slice, in RAS mm",
        "r_mm": mid,
        "margin_mm": max(2.0, abs(float(basis[0, 0])), spread),
        "mirror_dice": dice,
        "slice_count": len(slices),
        "row_deviation_p95_mm": spread,
        "left_direction": "decreasing R",
    }


def _side(line, mask, inverse, origin, mid, margin):
    points = np.asarray(line, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("Expected finite (N,3) RAS points per streamline")
    # Weight by physical length, independent of point density and direction.
    arcs = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    length = arcs[-1]
    if length > 2000 or not np.isfinite(length):
        raise ValueError(
            "Implausible tract length. Verify coordinate units and geometry."
        )
    if length < 10 or np.ptp(points[:, 2]) < 10:
        return "short_or_flat"
    n = int(np.ceil(length))
    t = (np.arange(n) + 0.5) * (length / n)
    xyz = np.column_stack([np.interp(t, arcs, values) for values in points.T])
    ijk = np.rint((xyz - origin) @ inverse.T).astype(np.intp)
    inside = ((ijk >= 0) & (ijk < mask.shape[::-1])).all(axis=1)
    if mask[tuple(ijk[inside, ::-1].T)].sum() < 0.9 * n:
        return "outside_reference"

    offset = xyz[:, 0] - mid
    sign = 1 if np.median(offset) > 0 else -1
    # Check original vertices too, so even a brief contralateral excursion
    # cannot disappear between resampled points.
    if np.min(sign * (points[:, 0] - mid)) < -margin:
        return "crosses_plane"
    ends = points[[0, -1]]
    higher = ends[np.argmax(ends[:, 2])]
    if abs(ends[0, 2] - ends[1, 2]) < 1.5 or sign * (higher[0] - mid) <= margin:
        return "near_midline"
    clear = sign * offset > margin
    superior = xyz[:, 2] >= points[:, 2].max() - np.ptp(points[:, 2]) / 3
    if clear.mean() < 0.65 or clear[superior].mean() < 0.9:
        return "near_midline"
    return "right" if sign > 0 else "left"


def split_sides(streamlines, brain_mask_zyx, ijk_to_ras):
    """Partition CST candidates by index. Ambiguous lines are never reassigned.

    Expects a verified whole-brain mask in the same RAS world as the fibers,
    with a voxel-center affine. Reject a bad reference instead of assuming R=0.
    """
    mask, basis, origin = _aligned_mask(brain_mask_zyx, ijk_to_ras)
    plane = _estimate_midline(mask, basis, origin)
    inverse = np.linalg.inv(basis)
    groups = {"left": [], "right": [], "uncertain": []}
    reasons = Counter()
    for index, line in enumerate(streamlines):
        label = _side(line, mask, inverse, origin, plane["r_mm"], plane["margin_mm"])
        if label not in ("left", "right"):
            reasons[label] += 1
            label = "uncertain"
        groups[label].append(index)
    counts = {key: len(items) for key, items in groups.items()}
    if reasons["outside_reference"] > sum(counts.values()) * 0.2:
        raise ValueError(
            "Poor fiber-mask overlap. Check registration, RAS/LPS and units."
        )
    return {
        **groups,
        "midline": plane,
        "summary": counts,
        "uncertain_reasons": dict(reasons),
    }
