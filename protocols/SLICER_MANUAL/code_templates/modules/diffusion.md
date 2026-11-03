# Diffusion module semantics

## DWIToDTIEstimation

Purpose: fit a diffusion tensor and associated outputs from eligible DWI.
Resolve the DWI and mask in the same current scene/space. Inspect fields for
input DWI, optional mask, output tensor/baseline, estimation method and negative-
eigenvalue handling. Use actual schema names and enum values. Choices such as
least-squares/weighted fitting are scientific parameters governed by the selected
Protocol, not display preferences.

The backend may generate a mask when omitted. Record its actual source and
geometry. Do not claim that mask generation is an implicit algorithm default
without observing that behavior. Verify output classes, geometry and values.

## DiffusionTensorScalarMeasurements

Purpose: derive a selected scalar from a tensor volume. FA, diffusivity measures
and other operations are not interchangeable. Select the installed operation
enumeration, tensor input and appropriate output type. A DWI node cannot replace
the tensor merely because both contain diffusion-related data.

The fitting method was chosen upstream; scalar generation does not repair a
failed tensor fit. Verify finite values and a task-appropriate range. Window/
level and color display affect presentation, not quantitative voxels.

## DiffusionWeightedVolumeMasking

Purpose: generate a mask from diffusion data using that module's method. Inspect
its required input/output fields, masking controls and any baseline output.
Check nonempty, plausible support in the DWI reference space. A nonempty mask
alone does not establish anatomical quality.

## Dependencies and next reads

For input representation/conversion use [diffusion operations](../topics/diffusion.md) (`code_templates/topics/diffusion.md`).
For a visible parameter panel use [foreground operations](../topics/foreground.md) (`code_templates/topics/foreground.md`).
Use named installed schema queries for exact controls; do not read the whole
manual to find one option. Follow DMRI_METRICS or the explicitly selected
scientific pipeline when carrying out a broader processing task.
