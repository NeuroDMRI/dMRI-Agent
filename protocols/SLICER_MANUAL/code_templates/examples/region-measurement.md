# Example: compare scalar values and review their regions

Request: "Compare mean FA in these two regions and show me where they were measured."

Use [measurements](../topics/measurements.md)
(`code_templates/topics/measurements.md`). This illustration does not supply region
definitions, normal ranges or a diagnosis.

## Translate into operations

1. Resolve the subject, actual FA volume, intended regions and statistic. Existing
   FA may be sufficient; do not rerun tensor estimation just because DWI is present.
2. Check region provenance and physical alignment. If their relation to FA is
   unresolved, use [spatial relationships](../topics/spatial.md)
   (`code_templates/topics/spatial.md`) and resolve that dependency first.
   A common array size or a plausible overlay is not registration evidence.
3. Measure the underlying scalar values using the appropriate verified interface.
   Retain the source data and report valid sample counts and any explicit exclusion
   rule; do not silently drop zero values or alter masks to improve the comparison.
4. Display the actual regions over the measured reference. Visual review checks
   placement and coverage; it does not substitute for numeric sampling.

## Adapt the request

A different scalar map or statistic changes the measurement contract. A request
for values along fibers requires the appropriate bundle sampling/array definition,
not voxel-ROI averaging. Comparisons across visits or subjects add correspondence
and acquisition/processing comparability requirements; they do not automatically
authorize new registration or a group analysis.

## What establishes completion

Report the requested values, region/input identity, sample counts, units and
unresolved limitations. Explain an observed difference without inventing a disease
interpretation. Export a table only when requested or needed by the task.
