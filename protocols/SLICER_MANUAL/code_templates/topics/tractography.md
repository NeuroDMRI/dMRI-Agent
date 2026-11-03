# Translate region-related tractography requests

First decide whether the requested action generates new streamlines or selects
from existing streamlines. A valid existing tractogram can support a selection
without rerunning DWI preprocessing or tracking.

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

If the user explicitly asks for endpoints connecting A and B, keep that condition:
one endpoint in A and the other in B, allowing reversed streamline direction.
Do not substitute AND pass-through selection, or A-seeding with a B waypoint.
Reusing an existing tractogram with a verified endpoint-aware filter is the first
route. If unavailable, report the specific gap; new tracking is not automatically
necessary or sufficient. Clarify only genuinely ambiguous connection wording.

## Input-dependent plan

1. Resolve the user's relationship, scope, regions and requested output/display.
2. Inventory only relevant tractograms, ROIs, segmentations and DWI derivatives.
3. Establish ROI identity from its actual mapping and validate spatial relations
   with [regions](regions.md) (`code_templates/topics/regions.md`) and [spatial](spatial.md) (`code_templates/topics/spatial.md`) when not already known.
4. If a suitable tractogram exists, select using a verified filter. SlicerDMRI
   `FiberBundleLabelSelect` supports label inclusion/exclusion; read
   [tractography modules](../modules/tractography.md) (`code_templates/modules/tractography.md`) for that interface.
5. If tracking is required, load the appropriate pipeline (for example WMA),
   verify preprocessing/mask/gradient prerequisites, and state the added work.
   ROI-seeded tracking is a candidate-generation option; it does not guarantee
   the same coverage as whole-brain tracking followed by selection.
6. Inspect module parameters, prepare/show controls when requested, and run the
   authorized operation with distinct output nodes/files.
7. Verify retained full streamlines against the requested condition, inspect
   counts and data arrays, then present the reference, ROI and fibers together.

Check the filter's actual input representation. A single-labelmap selector does
not accept several independent masks merely because it supports multiple labels.
Overlapping ROIs need a verified encoding or staged selection that preserves
the intended boolean relationship. Do not overwrite overlapping labels and
silently lose a required region; preserve streamline identity when combining sets.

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

The same plan applies to any named region. For example, a request for fibers
passing through the corpus callosum uses a validated CC ROI as the inclusion.
It does not establish that a seed called CC is correct, nor that the result is a
validated anatomical tract subdivision. Load atlas-specific instructions only
when resolving that ROI; no label ID or subject path is hardcoded here.
