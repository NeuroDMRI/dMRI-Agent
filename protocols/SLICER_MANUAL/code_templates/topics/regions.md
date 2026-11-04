# Segmentations, labels and reusable ROIs

## Identify the representation and meaning

An anatomical region may come from an existing segment, an atlas labelmap,
a model-specific parcellation, a manual markup, or a new segmentation task.
Reuse a valid requested derivative before deciding to regenerate it. Establish
subject, source model/atlas/version, space and the intended anatomical meaning.

Segment IDs, integer label values, segment names and display colors are different
identifiers. Resolve labels from the actual model mapping/LUT and inspect the
values present in the output. Never infer anatomical identity from a filename,
color, old success flag or network-class index alone.
The requested anatomical name does not identify the producing atlas/model.
Resolve provenance before consulting a model-specific mapping. A label number
in another Protocol's deployment example is not evidence about this scene.

## Derive an ROI

1. Determine whether the request means one region, a union, an intersection,
   a connected component, a geometric region, or a specified subregion.
2. Resolve exact segment IDs or label values and check they exist.
3. Extract only those regions. For a binary ROI from labels the operation is
   membership in the selected values, not all nonzero values in a parcellation.
4. Preserve source geometry and any transform. If another grid is required,
   resample a copy with nearest-neighbor interpolation and verify the relation.
5. Check nonempty voxels, type, bounds and overlap with the intended source.

For an unchanged direct extraction, compare the result against the actual source
labels in a common physical space. Erosion, dilation, smoothing, thresholding
or sparse seeding changes the ROI and needs a task-specific reason. Do not
silently alter a region to get a larger, faster or more attractive tractogram.

A markups ROI box describes a geometric volume. It is not automatically an
anatomical segmentation or an equivalent substitute for an irregular labelmask.
If the requested region is absent, explain the evidence and choose only a method
supported by the task; another nonempty label is not an interchangeable fallback.

For a missing anatomical ROI, first check the established segmentation method,
weights and runtime. A threshold/direction heuristic or geometric midline slab is
only a candidate unless its anatomical extent has been independently reviewed
for this subject. A screenshot can help review an overlay; the model's visual
impression alone does not supply that validation. Keep unverified candidates
explicitly named as such, and do not feed them into an anatomical result as though
they were a validated parcellation. If manual delineation is the appropriate
route, prepare the reference and editor and explain the review needed in ordinary
clinical language; do not ask the user to supply voxel indices or label IDs.

## Plan by the requested effect

- Display existing segmentation: resolve IDs, show an appropriate reference and
  overlay; no segmentation computation is needed.
- Edit segmentation: use the relevant effect/method and its verified parameters;
  operate on a task-owned copy when preservation is required.
- Create an ROI for downstream processing: confirm whether it is a seed, mask,
  inclusion, exclusion, endpoint or measurement region before conversion.
- Generate a missing anatomical parcellation: select its established processing
  Protocol and check actual prerequisites/weights; this is a separate computation.

Read [segmentation modules](../modules/segmentation.md) (`code_templates/modules/segmentation.md`) for interfaces,
[spatial relationships](spatial.md) (`code_templates/topics/spatial.md`) for alignment, or
[region-related tractography](tractography.md) (`code_templates/topics/tractography.md`) for downstream fiber selection.
For DDParcel-specific mappings load DDParcel section 1.4; do not promote one
deployment's label number into a universal Slicer rule.
Follow the chosen method's input contract rather than universally requiring T1:
DDParcel uses DWI-derived maps, while other methods may require structural imaging.
