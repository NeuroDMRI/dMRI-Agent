# Quantitative region measurements

Quantitative comparisons require measurements of the underlying scalar values.
Brightness, screenshots and a fiber's display color are not numeric samples and
do not establish tissue damage. Resolve the requested quantity and regions first.

## Resolve inputs and measurement meaning

Discover the intended scalar volume and regions in the scene. Establish subject,
acquisition, quantity, units, segment/label identity, and left/right orientation.
Resolve duplicate names through provenance rather than selecting the first match.
Read [regions](regions.md) (`code_templates/topics/regions.md`) and
[spatial relationships](spatial.md) (`code_templates/topics/spatial.md`) only for
unresolved identity or alignment. Resampling alone cannot establish registration.

For region averages, establish the voxel mask in the scalar volume's physical
space, including parent transforms. For discrete masks requiring another grid,
use nearest-neighbor interpolation on a copy after the mapping is established.
Confirm nonempty samples and report valid/invalid counts. Do not silently remove
zeros, clip FA into [0,1], change masks or drop outliers to improve results.
Positive FA alone does not establish brain-tissue membership or anatomical validity.

## Choose the appropriate operation

Slicer's `SegmentStatistics` is a relevant scripted module for segment-wise
scalar-volume measurements. Inspect its current help and public logic interface;
resolve the segmentation, scalar volume, enabled statistics and output table.
A segmentation input may require converting selected labelmap regions first.
Do not assume statistics are enabled merely because the module is open.

For a simple mean, the reference-volume helper below provides a mask on the
scalar grid, including parent transforms, without altering the original ROI.
Resolve `segmentation`, `volume` and exact `segment_ids` before calling it;
do not strip an existing alignment or treat its presence alone as ambiguity.
Ask about alignment only when its intended mapping is unresolved.

```python
def measure_regions(segmentation, volume, segment_ids):
    import numpy as np
    import slicer
    data = slicer.util.arrayFromVolume(volume)
    rows = []
    for sid in segment_ids:
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(segmentation, sid, volume)
        values = data[mask > 0]
        finite = np.isfinite(values)
        rows.append({"segment_id": sid, "count": int(values.size),
                     "invalid_count": int((~finite).sum()),
                     "mean": float(values.mean(dtype=np.float64))
                     if values.size and finite.all() else None})
    return rows

__execResult = measure_regions(segmentation, volume, segment_ids)
```

A null mean requires resolving empty coverage or invalid values, not silently
excluding them. The helper retains zeros. For `SegmentStatistics`, result keys
are tuples such as `(segment_id, "ScalarVolumeSegmentStatisticsPlugin.mean")`,
not nested dictionaries. Inspect the installed logic for other statistics.

For each requested region report the requested statistic, valid voxel count,
units, input identity and any explicitly chosen exclusion rule. Preserve the
quantitative volume. Export a table when requested; do not require a destination
directory merely to answer a simple in-session measurement question.

Bundle measurements require the correct scalar arrays, definitions and sampling;
they are not interchangeable with mean FA over a voxel ROI. A comparison across
visits or subjects additionally needs comparable acquisition/processing and
appropriate spatial correspondence. Do not silently turn a two-region request
into a cohort or significance analysis.

## Interpretation and display

Separate observed values, technical limitations and clinical interpretation.
A numerical difference alone does not establish disease, causality or a normal
reference range. With actual pixel input, visual review can identify an apparent
ROI/reference mismatch or partial coverage to investigate, but quantitative
results must come from the data. Present the regions over the actual scalar
reference when helpful and state checks that remain incomplete.
