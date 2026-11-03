# Display and navigation module semantics

## Data and Volumes

Data exposes scene organization, node visibility and transform relationships.
Hiding a node is not removing it; moving a hierarchy item is not registration.
Volumes exposes volume display and related properties. Check actual window/
level, color mapping and selected node before changing display. Do not edit
quantitative data as a substitute for choosing suitable display settings.

Slice backgrounds/foregrounds/labels belong to view composition, so selecting a
volume in a module alone may not put it into the intended layer.

## Models and Markups

Models handles surface display, opacity, representation, scalar coloring and
clipping. Markups handles control-point geometry and related displays. Inspect
their exact selected nodes and public display APIs. A markup position is in a
coordinate system and may be transformed; it is not an arbitrary voxel index.

## VolumeRendering

Choose the actual volume, rendering display node, visibility, preset/transfer
functions and any cropping ROI. Presets and cropping alter visualization; they
do not establish a segmentation or remove voxels from the source data. Verify
that a blank render is not due to cropping, opacity, camera or a hidden view.

## TractographyDisplay

Requires SlicerDMRI and a fiber bundle. Inspect line/tube/glyph representation,
coloring, scalar/tensor arrays, opacity and subsampling. The underlying fiber
count may exceed the displayed count. Interactive Markups ROI selection can
filter by a geometric region; an anatomical labelmap selection belongs to the
appropriate filtering module instead. Preserve the original bundle and verify
whether a requested extraction is only displayed or materialized as new data.

Read [display operations](../topics/display.md) (`code_templates/topics/display.md`) for a small view/layer procedure.
Use the current module's installed help or an exact public interface to resolve
additional controls, rather than reading every domain card.
