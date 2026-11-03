# Registration and resampling module semantics

## Transforms

Use to inspect, assign, edit or harden an existing transform through its public
interface. Resolve the transform and the nodes it affects. Assignment changes
world mapping; hardening changes the data representation. Avoid hardening or
inverting a user's original transform as an incidental display operation.

Inspect linear versus nonlinear type, parent transforms and intended mapping
direction. Node names such as "to_reference" are hints, not sufficient evidence.
Test the actual relationship rather than relying on equal dimensions.

## BRAINSFit and other registration modules

Use only when the task requires estimating a registration supported by the
selected scientific workflow. Inspect the installed fixed/moving roles, initial
transform, output transform/image, transform model, metric, masks and optimizer
controls. Names, ranges and supported transform stages are version-specific.
Do not silently change the model/metric to make a run succeed.

An output image and an output transform serve different downstream needs.
Saving a resampled moving image is not the same as attaching a transform to the
original node. Verify the requested direction and reference lattice.

## ResampleScalarVectorDWIVolume or another verified resampler

Identify the representation being resampled, exact reference image, transform
direction and interpolation. Use nearest-neighbor for discrete labels; use the
processing Protocol's interpolation for continuous images. DWI/vector/tensor
data may require additional metadata/orientation handling; a scalar resampling
recipe is not a universal diffusion conversion method.

Module availability is installation-dependent. Another installed registration
algorithm is not an authorized substitute merely because a requested module is
absent. Refer to [spatial relationships](../topics/spatial.md) (`code_templates/topics/spatial.md`) for the common
contract and [foreground operations](../topics/foreground.md) (`code_templates/topics/foreground.md`) for panel preparation.
