# Tractography module semantics

## BundleSelection

<!-- match: 纤维束 纤维筛选 ROI的纤维束 ROI选束 选束 神经纤维 纤维追踪 tractography streamline streamlines waypoints select_fibers -->
For existing streamlines, verify ROI identity and spatial alignment first.
In Slicer Python, use SlicerDMRI and the local CPU selector. Each ROI is
`(labelmap_id, positive_integer)` or `(segmentation_id, binary_segment_id)`.
Use actual MRML and segment IDs. Omit every condition the user did not request.

```python
from DMRIAgentLib import slicer_agent as sa
__execResult = sa.select_fibers(bundle_id,
    include=[(seg_id, waypoint_id)], exclude=[(label_id, veto_value)],
    endpoints=[(seg_id, end_a), (seg_id, end_b)], name="ROI candidates")
```

All waypoints must be crossed in any order. Any exclusion rejects the line.
Two endpoints must fall one in each ROI, allowing reversal. Passage tests
line segments between samples against half-open voxels. Point contact alone
does not count. For OR across labels consider FiberBundleLabelSelect.
Linear parents are applied. Resolve nonlinear alignment separately.

`preview=True` only counts. Otherwise verify `ok`, `selected_lines` and
`output_id`. A new node keeps whole streamlines. The source stays unchanged.
Zero matches create no node. Preserve the conditions when investigating.
For named tracts see NamedBundles. For new tensor tracking read
TractographyLabelMapSeeding. A seed alone does not establish tract identity.

## NamedBundles

<!-- match: 皮质脊髓束 弓状束 上纵束 钩束 CST AF SLF corticospinal arcuate TractCloud TractSeg 指定纤维束 -->
Resolve the target, side, required representation and patient space. In Slicer
use `slicer_bundle` for CPU TractCloud on an existing whole-brain FiberBundle
and an aligned, binary whole-brain mask labelmap. Use their actual scene IDs.
If only a native DWI is present, slicer_bundle also accepts that node as
source_id with reference_id omitted. It verifies the single-shell preset
(baseline and b=1000 ±100), runs SlicerDMRI WLS tensor tracking (2 mm grid)
and keeps the new mask and whole-brain streamlines. Reuse those for later
requests. For other acquisitions select a suitable tracking protocol first.
Specify the standard abbreviation (e.g. `CST`, `AF`) and the requested patient
side. Single-side selection is available for CST. Other classes require `both`.
Use the default names listing for IDs, DWI shell information and provenance.
Match whole_brain to reference_id and dwi_id. Never use a candidate as its
own whole-brain input. With multiple plausible subjects, clarify which one.
An unverified import requires independent provenance. Never choose by list
position or count. For a follow-up on the same data pass the previous result's
`source_id`, `reference_id` and `input_check` directly to `slicer_bundle`.
The tool takes a fresh snapshot and checks the pair before classification. On a
mismatch inspect the scene and resolve input identity before any retry. Report
reused_output, classification_cached and preparation.reused accurately. A successful
readback verifies the output node, line and point counts, geometry against
the selected source lines, RAS bounds and display visibility. For CST compare
the superior endpoints with the requested side. Report these results and
uncertainty directly. Only re-query for missing or conflicting evidence or
a further request. Numeric checks cannot establish anatomical accuracy.
A display module alone cannot confirm availability of the separate CPU worker.

In Slicer Python use `from DMRIAgentLib import slicer_agent as sa` and
`__execResult = sa.tractography_capabilities()` to inspect modules and packages
without installing anything. Package discovery cannot confirm weights or GPU.

- Reuse verified named outputs or atlas assignments with matching provenance.
  WMA/ORG operates on a suitable whole-brain tractogram. TractCloud also needs
  whole-brain fibers. Its common CST class combines sides. Verify the installed
  label mapping and use separate spatial evidence to restrict laterality.
- TractSeg has a fixed label set with side-specific entries. Verify the
  optional runtime, inputs, orientation and output type. A mask alone does
  not supply streamlines. Its tracking workflow needs additional steps.
- For explicit ROI definitions read BundleSelection. With no suitable fibers,
  inspect DWI or tensor data and an appropriate tracking protocol first.
  If the name has no supported definition, obtain trusted ROIs or a reference
  bundle. Never assign an anatomical name from appearance or counts alone.

Do not start optional installers or downloads during inspection. Return
method, ROI or atlas provenance, side, line count and remaining uncertainty.
Check the trajectory and alignment in Slicer.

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

## TractographyLabelMapSeeding

The SlicerDMRI CLI identifier on Slicer 5.12.3 is
`TractographyLabelMapSeeding` (Python `slicer.modules.tractographylabelmapseeding`,
GUI **Tractography ROI Seeding**). This performs deterministic tensor tracking
from the indicated label in a labelmap. For cases 3.6 and 3.7, inspect the
existing `vtkMRMLDiffusionTensorVolumeNode` and `vtkMRMLLabelMapVolumeNode`
in the scene before looking for files. Confirm matching grid and transforms,
and read the actual label values. Create a distinct `vtkMRMLFiberBundleNode`
for the result.

The following parameters were verified on Slicer 5.12.3. The FA thresholds,
step and lengths reproduce the book example. This example uses a 2 mm regular
world-space seed grid, which requires `UseIndexSpace=False`.

```python
bundle = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLFiberBundleNode", "SeededFibers")
cli = slicer.cli.runSync(slicer.modules.tractographylabelmapseeding, None, {
    "InputVolume": tensor.GetID(),
    "InputROI": seedLabelmap.GetID(),
    "OutputFibers": bundle.GetID(),
    "ROIlabel": seedLabelValue,
    "ThresholdMode": "FractionalAnisotropy",
    "ClTh": 0.30,
    "StoppingValue": 0.25,
    "StoppingCurvature": 0.70,
    "IntegrationStepLength": 0.5,
    "MinimumLength": 20.0,
    "MaximumLength": 800.0,
    "UseIndexSpace": False,
    "SeedSpacing": 2.0,
    "RandomGrid": False,
})
assert cli.GetStatusString() == "Completed", cli.GetErrorText()
```

After completion, read `bundle.GetPolyData().GetNumberOfLines()` and point
count, measure lengths in mm, and check whether the lines intersect the seed
label in the same spatial coordinate system. A seed region limits placement of
start points. If the task requires selecting existing fibers by a passage ROI,
inspect FiberBundleLabelSelect instead.

For a 3D line view, call `bundle.CreateDefaultDisplayNodes()`, show
`bundle.GetLineDisplayNode()` and hide the tube/glyph representations as needed.
Inspect the scene in 3D. When saving `.vtp`, generic `slicer.util.saveNode` may
select the TRX writer on this installation. The native MRML storage API was
verified for an authorized output path:

```python
storage = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLFiberBundleStorageNode")
storage.SetFileName(str(outputPath))
storage.SetCoordinateSystem(storage.CoordinateSystemRAS)
assert storage.WriteData(bundle)
```

For case 3.7, an anatomically identified ROI requires a reliable annotation
or user-marked label. A computational test ROI can demonstrate seed/export and
tracking mechanics; record its provenance with the output.

## Other fiber modules

FiberTractMeasurements computes
measurements from bundles; inspect the actual scalar/tensor arrays and units it
requires. TractographyDisplay handles presentation and interactive geometric
selection, whose region may differ from an anatomical labelmask.

Resolve a request with [region-related tractography](../topics/tractography.md) (`code_templates/topics/tractography.md`).
The processing Protocol governs new tracking. Sources: [ROI selection schema](https://github.com/SlicerDMRI/SlicerDMRI/blob/master/Modules/CLI/FiberBundleLabelSelect/FiberBundleLabelSelect.xml),
[UKF schema](https://github.com/pnlbwh/ukftractography/blob/master/UKFTractography/UKFTractography.xml).
