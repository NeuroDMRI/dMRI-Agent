# Diffusion inputs and derived maps

Select the operation from the available data and requested result; do not run a
full diffusion pipeline merely to display a valid existing derivative.

## Input readiness

Establish subject, processing history, diffusion volumes, b-values/vectors,
coordinate conventions and mask. A generic scalar/vector node does not itself
prove that Slicer has the required diffusion metadata. Prefer the established
conversion/import route; do not manually rebuild gradient metadata in scene glue.

- DICOM: use the structured DICOM import route and its supported diffusion plugin.
- NIfTI plus bval/bvec: follow the selected conversion guidance, commonly the
  verified DWIConvert FSLToNrrd route, then load the diffusion-aware result.
- Existing NHDR/NRRD: check associated data, geometry and actual DWI node type.

For conversion controls consult [I/O modules](../modules/io.md) (`code_templates/modules/io.md`) only as needed.
Preprocessing status cannot be inferred from a convenient filename. Check whether
the task needs correction or already supplies eligible preprocessed data.

## Tensor and scalar tasks

For tensor estimation inspect `DWIToDTIEstimation`, select actual DWI/mask nodes,
and use the chosen processing method and overrides. The existing backend may
generate a mask if one is omitted; report what actually happened rather than
attributing an automatic step to the CLI by assumption.

For FA, MD or another tensor-derived scalar, confirm that the input is a tensor
node and inspect `DiffusionTensorScalarMeasurements`. The operation selection is
an enumeration in the installed schema, not a free-form abbreviation. Preserve
the scientific Protocol's fitting and eigenvalue-handling choices.

Existing tensor data may avoid repeating estimation; existing scalar data may
need only loading or presentation. Multi-shell/microstructure models require
their own scientific Protocol and prerequisites; a tensor workflow is not an
automatic substitute. Read [diffusion modules](../modules/diffusion.md) (`code_templates/modules/diffusion.md`) for
concise module semantics and parameter relationships.

## Verify and present

Check output class, geometry, finite voxels and a task-appropriate numerical
range/count. FA visualization settings do not alter the underlying numeric data.
Verify requested saves and use the returned exact node IDs downstream. Report
automatic masks, actual fitting options and limitations when relevant.

For ROI tracking continue with [region-related tractography](tractography.md) (`code_templates/topics/tractography.md`)
only when requested. Computing FA successfully does not validate segmentation,
registration, a selected bundle, or a whole-brain tractography workflow.
