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
These distinctions also govern readiness/QC: absent endpoint, exclusion or
density conditions are not defects in a pass-through request. Counts or a broad
fan shape alone cannot prove failure; check which bundles are actually displayed.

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
   Prefer this installed selector over a custom point-only loop, which can miss
   crossings between stored points.
5. If tracking is required, load the appropriate pipeline (for example WMA),
   verify preprocessing/mask/gradient prerequisites, and state the added work.
   ROI-seeded tracking is a candidate-generation option; it does not guarantee
   the same coverage as whole-brain tracking followed by selection.
6. Inspect module parameters, prepare/show controls when requested, and run the
   authorized operation with distinct output nodes/files.
7. Verify retained full streamlines against the requested condition, inspect
   counts and data arrays, then present the reference, ROI and fibers together.

Do not invent an anatomical ROI from midline coordinates, FA/direction thresholds
or connected components. A plausible screenshot does not validate it. Resolve
missing segmentation prerequisites first. Explicitly authorized candidate-based
demonstrations must label regions and fibers as provisional, not anatomical success.

Verify the filter's input representation: multiple labels do not imply support
for multiple independent masks. For overlapping ROIs, use verified encoding or
staged selection; preserve boolean conditions and streamline identity instead
of overwriting overlaps.

When tracking uses a voxel-indexed seed/mask, check the grid against the actual
DWI input, not only against the anatomical parcellation. Keep seed and tracking
mask independent. Preserve installed thresholds unless the processing Protocol
or explicit task justifies an override.

## Acceptance

Record the source tractogram or tracking method, region provenance, resolved
labels, boolean/endpoint conditions, sampling/tolerance settings, input/output
counts, transforms and saved output paths. Check inclusion independently where
feasible; endpoint-only checks can miss a fiber crossing a region between points.
An empty result is reportable evidence, not permission to change the ROI.

Apply this plan to any region, including CC; atlas labels are not universal.
