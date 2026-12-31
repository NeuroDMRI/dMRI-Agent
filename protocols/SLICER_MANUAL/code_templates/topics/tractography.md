# Translate region-related tractography requests

Distinguish new tracking from selection. Reuse a suitable tractogram without
repeating preprocessing or tracking.

## Resolve the relationship

| Requested relationship | Implementation intent |
|---|---|
| Track from a region | Use that region as a seed; choose a separate tracking mask |
| Fibers through one region | Inclusion/waypoint selection on complete streamlines |
| Through any of several regions | Union/OR of inclusion conditions |
| Through all specified regions | Intersection/AND of inclusion conditions |
| Avoid regions | Explicit exclusion with its stated combination logic |
| Start/end in or connect regions | A verified endpoint-aware condition |
| Fibers within a region | Clarify full-streamline selection versus geometric clipping |

Seeds determine starting points, masks constrain propagation, and waypoints
filter trajectories. Pass-through selection is not endpoint selection. Do not
silently add a bilateral, endpoint, length or tract-name requirement. Streamlines
are computational estimates, not proof of every biological connection.
Absent endpoint, exclusion or density conditions are not defects in pass-through
selection. Verify the requested relationship and displayed datasets; counts or
appearance alone cannot establish correctness.

Endpoint connections require one endpoint in A and the other in B, in either
direction. AND pass-through or A-seeding with a B waypoint is insufficient.
Prefer a verified endpoint-aware filter on existing fibers; report a missing
filter instead of assuming new tracking solves it. Clarify ambiguous connection
wording.

## Input-dependent plan

1. Resolve the user's relationship, scope, regions and requested output/display.
2. Inventory only relevant tractograms, ROIs, segmentations and DWI derivatives.
3. Establish ROI identity from its actual mapping and validate spatial relations
   with [regions](regions.md) (`code_templates/topics/regions.md`) and [spatial](spatial.md) (`code_templates/topics/spatial.md`) when not already known.
   If the target ROI is missing, read the regions reference and resolve its
   generation method and prerequisites before starting new tracking.
4. If a suitable tractogram exists, select using a verified filter. SlicerDMRI
   `FiberBundleLabelSelect` supports label inclusion/exclusion; read
   [tractography modules](../modules/tractography.md) (`code_templates/modules/tractography.md`) for that interface.
   For endpoint pairs, multiple binary segments or crossings between stored
   samples, read `slicer_manual(module="tractography", section="BundleSelection")`.
   For anatomical names check the NamedBundles section before selecting a method.
5. If tracking is required, load the appropriate pipeline (for example WMA),
   verify preprocessing/mask/gradient prerequisites, and state the added work.
   ROI-seeded tracking is a candidate-generation option; it does not guarantee
   the same coverage as whole-brain tracking followed by selection.
6. Inspect module parameters, prepare/show controls when requested, and run the
   authorized operation with distinct output nodes/files.
7. Check module completion, conditions, counts and intact streamlines/arrays.
   Present requested layers; add an ROI surface only when requested or needed
   to resolve an alignment concern.

Do not treat a convenient numerical or geometric mask as an established anatomical
region. Resolve missing segmentation prerequisites first. An explicitly requested
candidate demonstration must identify anatomical validation as incomplete.

Verify the filter's input representation: multiple labels do not imply support
for multiple independent masks. For overlapping ROIs, use verified encoding or
staged selection; preserve boolean conditions and streamline identity instead
of overwriting overlaps.

When tracking uses a voxel-indexed seed/mask, check the grid against the actual
DWI input, not only against the anatomical parcellation. Keep seed and tracking
mask independent. Preserve installed thresholds unless the processing Protocol
or explicit task justifies an override.

## Acceptance

Record source/method, region provenance, labels, boolean/endpoint conditions,
sampling/tolerance, counts, transforms and saved paths. Routine visualization
does not require exhaustive intersection proofs or repeated finer sampling.
For a specific precision concern, load [selection validation](selection-validation.md)
(`code_templates/topics/selection-validation.md`). Empty results do not authorize
changing the ROI. Save and finish once the requested result is verified.

Apply this plan to any region; atlas labels are not universal.
