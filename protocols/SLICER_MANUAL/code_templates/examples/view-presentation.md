# Example: combine slice and 3D presentation changes

Request: "Show the sagittal slice in the 3D view, make the background white, then
let me inspect the result in four windows."

Use [display](../topics/display.md) (`code_templates/topics/display.md`). The
example's orientation, color and layout are user choices, not application defaults.

## Translate into operations

1. Read the current layout, reference layers, actual slice orientations and target
   3D view. Identify the requested sagittal plane by orientation, not view color.
2. Show that plane in 3D through slice-plane visibility. Intersection lines are a
   separate feature. Do not hide other planes unless the request says "only".
3. Set both 3D background colors to white. Preserve data, quantitative window/level,
   unrelated visibility and camera unless another requested effect needs adjustment.
4. Switch to the requested four-view layout and re-resolve its widgets. Read back
   visibility, orientation, reference layers and both background colors. Inspect
   an actual capture when confirming appearance; do not infer it from a file path.

## Adapt the request

A different orientation, oblique reformatted plane, solid color, gradient or
layout changes the corresponding view state. "Put the slice through this lesion"
adds a verified world-space target; it does not authorize changing the image
geometry or inventing a lesion location. An absent view requires resolving the
layout or target rather than silently operating on another view.

## What establishes completion

The requested view state and appearance are verified, while source volumes,
segmentations and fibers remain unchanged. This presentation check does not
validate the displayed anatomy or processing result.
