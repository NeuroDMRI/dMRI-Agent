# Coordinates, transforms and alignment

Before combining nodes, record their subject, native/reference space, parent
transform, dimensions, spacing, origin and orientation. Slicer commonly exposes
RAS world coordinates; files may encode LPS. Read the format and actual matrices
rather than adding a guessed axis flip.

## Distinguish the operations

| Operation | Effect |
|---|---|
| Assign a parent transform | Changes a node's mapping/display in world space |
| Harden a transform | Incorporates a mapping into the data representation |
| Resample to a reference grid | Creates samples on another image lattice |
| Registration | Estimates a mapping from evidence and a specified objective |

Applying an existing validated transform does not require new registration.
Grid resampling does not establish anatomical registration. Equal dimensions
or overlap of bounding boxes does not establish alignment.

An apparently displaced overlay does not establish its cause. First check the
selected subject/reference, existing transforms and their direction, slice
orientation and actual evidence. Do not diagnose failed registration from a
screenshot alone or select rigid/affine/nonlinear registration merely because
the user said "adjust it". Establish the missing mapping and follow the selected
processing Protocol before proposing a new estimation step.

## Verify physical and index relationships

Read MRML volume geometry with the volume node's spacing/origin and IJK-to-RAS
matrix. `GetImageData()` buffer geometry is not the MRML physical mapping.
Account for parent transforms when comparing positions. For a nonlinear parent,
do not approximate the whole mapping by an unsupported linear matrix.

When a downstream algorithm indexes masks using DWI voxels, require the actual
index-to-world relationship and dimensions to match its contract. Resample
discrete labels with nearest-neighbor interpolation onto the actual reference.
For continuous intensities select interpolation from the scientific Protocol.
Work on copies; do not modify DWI gradient vectors or replace data headers to
make images appear aligned.

## Registration planning

Resolve fixed and moving roles, available initial transforms, relevant anatomy,
transform family, metric, interpolation and output intent. The fixed image is
usually the reference lattice; the task or module may specify otherwise. Never
assume a transform's direction from its filename. Record the exact direction
and verify application to a known point or appropriate image content.

After execution inspect outputs, transform attachment and geometry. Appropriate
slice overlays can reveal obvious problems, but successful execution, geometric
consistency and anatomical registration quality remain separate conclusions.
Read [registration modules](../modules/registration.md) (`code_templates/modules/registration.md`) only when estimating or
applying a registration through those controls; otherwise use focused scene glue.

See [regions](regions.md) (`code_templates/topics/regions.md`) for label extraction or [display](display.md) (`code_templates/topics/display.md`) for
presentation. Do not read all spatial/module references for a simple visibility
change whose inputs are already established.
