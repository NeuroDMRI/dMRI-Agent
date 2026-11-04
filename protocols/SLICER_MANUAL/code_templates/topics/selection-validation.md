# Validate streamline selection

Read this after resolving the requested inclusion/exclusion relationship and
physical alignment. It applies to any region, not a named anatomical bundle.

## Sampling accuracy

`FiberBundleLabelSelect` tests sampled points against voxel labels; it does not
compute exact segment/voxel intersections. A trajectory can briefly cross a
voxel corner between samples. Smaller steps reduce misses but no universal step
guarantees every intersection. Never enlarge the ROI to conceal this limitation.

For a small/thin ROI or an explicit all-crossings request, compare successively
finer selection steps on the same immutable source. A starting step at most
one twentieth of the smallest ROI voxel spacing is a practical check, not a
guarantee. Halve it and compare retained source streamline identities or full
point-sequence hashes, not counts alone. Keep the whole streamline and its
arrays; reversed point order may represent the same trajectory. Stop after a
bounded number of refinements if the retained set does not stabilize, reporting
the remaining uncertainty and cost rather than silently accepting an early set.
This refines selection accuracy, not the tracking algorithm or anatomical ROI.
Independent evidence takes precedence over a stable sampled set. If a known
crossing is missing, refine within the task's resource budget or report the task
as incomplete; do not describe the selection as complete.

## Independent evidence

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
test pass-through. Sampling convergence is evidence of stability, not proof of
exact inclusion or anatomical validity; state the distinction if no independent
checker is available.

Verify the output contains intact source streamlines, preserves associated
arrays, and leaves the original bundle and ROI unchanged. After a correction,
refresh the displayed bundle, saved scene and screenshot together. Report the
actual selection step and any unresolved approximation.

Source: [SlicerDMRI selection implementation](https://github.com/SlicerDMRI/SlicerDMRI/blob/master/Modules/CLI/FiberBundleLabelSelect/FiberBundleLabelSelect.cxx).
