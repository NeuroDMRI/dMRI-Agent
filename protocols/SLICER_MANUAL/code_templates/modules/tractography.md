# Tractography module semantics

## UKFTractography

Check the separate UKFTractography extension; SlicerDMRI alone does not supply it.
Input DWI, `maskFile` and `seedsFile` have distinct roles. The tracking mask
constrains propagation; the seed labelmap specifies starting regions, with
`seedLabels` selecting its values. Inspect alternative seeding/stopping options
and their precedence in the installed schema, not merely filled GUI controls.
Do not populate an intentionally unspecified seed with the tracking mask.

Controls such as `numTensor`, `seedsPerVoxel`, `stoppingFA`, `stoppingThreshold`
and step/length settings affect scientific behavior or workload. Preserve the
selected pipeline's choices and record defaults versus overrides. Increasing
density or reducing a stopping threshold cannot fix spatial misalignment.
Verify seed/mask grids against the actual DWI. Inspect real output fibers, not
just a nonempty filename. A backend seed-count safeguard is a resource constraint
to report, not permission to shrink anatomical labels silently.

## FiberBundleLabelSelect

GUI title: **Tractography ROI Selection**. This selects complete fibers from an
existing bundle using a labelmap. Key installed field names to inspect:

- `InputLabel_A`: selection labelmap; `InputFibers`: source bundle.
- `OutputFibers`: distinct result bundle.
- `PassLabel`, `PassOperation`: inclusion labels and OR/AND combination.
- `NotPassLabel`, `NoPassOperation`: exclusions and their OR/AND combination.
- `SamplingDistance`: spatial sampling in mm; record the installed value.

For an extracted binary ROI, inclusion normally selects label 1. A union of
anatomical sublabels differs from requiring every sublabel as a waypoint. Empty
exclusions mean no unrequested exclusion. This interface does not implement an
endpoint-only requirement merely by listing an inclusion label.

Sampling may miss brief crossings. Record the step; precision checks are optional:
[selection validation](../topics/selection-validation.md)
(`code_templates/topics/selection-validation.md`).

For staged selection, verify how the installed implementation represents no
inclusion restriction; an empty list and background label 0 are not interchangeable.
Never invent a dummy inclusion label. If unrestricted inclusion is unsupported,
use another verified filter or report the capability gap without changing the
requested boolean condition.

## Other fiber modules

TractographyLabelMapSeeding produces tensor-based tracking from selected labels;
it is not automatically equivalent to UKF. FiberTractMeasurements computes
measurements from bundles; inspect the actual scalar/tensor arrays and units it
requires. TractographyDisplay handles presentation and interactive geometric
selection, whose region may differ from an anatomical labelmask.

Resolve a request with [region-related tractography](../topics/tractography.md) (`code_templates/topics/tractography.md`).
The processing Protocol governs new tracking. Sources: [ROI selection schema](https://github.com/SlicerDMRI/SlicerDMRI/blob/master/Modules/CLI/FiberBundleLabelSelect/FiberBundleLabelSelect.xml),
[UKF schema](https://github.com/pnlbwh/ukftractography/blob/master/UKFTractography/UKFTractography.xml).
