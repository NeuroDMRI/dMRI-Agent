# Validate streamline selection

Use this reference for selection QA or a specific accuracy concern, after
resolving the inclusion/exclusion relationship and physical alignment. It applies
to any region, not a named anatomical bundle.

## Routine checks

Confirm the intended source, ROI, transforms, labels and boolean/endpoint
condition; check module completion and inspect the output count. Verify intact
source streamlines and associated arrays, leaving original fibers and ROI
unchanged. An empty or implausible result warrants investigation, not silently
changing the region or relationship.

For routine visualization, use the installed selector's sampling method and
record its actual step. A request for whole fibers means preserving complete
streamlines rather than clipping them; it does not itself require an exact
intersection proof. Do not automatically rerun at finer steps or audit every
excluded fiber. Once the requested result is verified, present, save and finish.

## Sampling accuracy

`FiberBundleLabelSelect` tests sampled points against voxel labels; it does not
compute exact segment/voxel intersections. A trajectory can briefly cross a
voxel corner between samples. Smaller steps reduce misses but no universal step
guarantees every intersection. Never enlarge the ROI to conceal this limitation.

Minor boundary differences from sampling do not by themselves fail a visualization
task. Describe the result as selection at the recorded sampling step, without
claiming mathematically exact inclusion.

## Optional precision checks

Use these when the user requires exhaustive inclusion or an observed discrepancy
could affect the intended analysis. If the required precision or added cost is
unclear, ask before escalating. Agree a bounded comparison of finer sampling
steps or use a verified intersection checker; compare source streamline identities
as well as counts. Do not chase convergence indefinitely. Stable sampled sets
are evidence of stability, not proof of exact inclusion or anatomical validity.
If the requested precision remains unresolved, report that limitation.

Verify both that retained fibers satisfy the requested relationship and that
excluded fibers do not contain missed crossings when completeness matters.
Prefer an available verified segment/voxel intersection checker in the ROI's
physical space. Account for transforms and the actual discrete voxel support.
In continuous IJK, voxel centers are integers and each voxel spans its center
plus/minus 0.5. A filled index range therefore spans `min_index - 0.5` through
`max_index + 0.5`. Using centers alone, or an exclusive array upper bound as a
physical edge, changes the region. Map streamline coordinates into this grid.
Do not substitute an arbitrary ROI's bounding box for its mask; that is valid
only for a verified filled rectangular region. Endpoint-only sampling does not
test pass-through.

After a correction, refresh the displayed bundle, saved scene and screenshot
together. Report the actual selection step and any unresolved approximation.

Source: [SlicerDMRI selection implementation](https://github.com/SlicerDMRI/SlicerDMRI/blob/master/Modules/CLI/FiberBundleLabelSelect/FiberBundleLabelSelect.cxx).
