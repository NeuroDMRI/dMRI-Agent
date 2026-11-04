# Views, layers and presentation

Start with what the user wants to see and the current scene. Choose the relevant
reference volume, overlay/segmentation, model or bundle by exact ID. Read current
layers, visibility, transforms and camera/slice state before changing them.

## Slices and layout

Use public scene APIs, for example:

```python
manager = slicer.app.layoutManager()
manager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
slicer.util.setSliceViewerLayers(background=reference_node)
slicer.util.resetSliceViews()
```

Select a layout suitable for the request; changing to four-up is an example,
not a mandatory step. `resetSliceViews` changes view fitting. For an overlay use
the appropriate foreground/label layer or segmentation display and set an
appropriate opacity. Preserve unrelated layer choices where possible.

Read slice composition through each slice widget's composite node. Slice
offsets are physical coordinates, not array indices. The Red/Yellow/Green names
do not establish anatomical orientation after reformatting: inspect the current
orientation. Use known RAS positions or the ROI's physical center to navigate.

### Slice planes inside a 3D view

`sliceNode.SetSliceVisible(True)` shows that slice plane in 3D;
`GetSliceVisible()` reads it back. This is distinct from slice intersection lines
or a model's 2D visibility. Do not search intersection APIs for this operation.
Keep native slice planes. If hidden, inspect the slice model display's
`Visibility3D` and opacity; do not substitute a textured/scalar-colored mesh.
Resolve the requested orientation from `GetOrientationString()`, not view color.
For "only this plane", hide the other slice planes with `SetSliceVisible(False)`.
Use `JumpSliceByCentering(r, a, s)` with a verified world-space target to position
the plane; use `sliceLogic.SetSliceOffset(distance)` for an offset along its normal.
Preserve unrelated slice positions unless the user requests coordinated movement.

### 3D background and layout changes

Resolve the target 3D widget and its view node. Set **both** background colors
for a solid background; changing only one leaves a gradient:

```python
view_node = manager.threeDWidget(0).mrmlViewNode()
view_node.SetBackgroundColor(1.0, 1.0, 1.0)
view_node.SetBackgroundColor2(1.0, 1.0, 1.0)
```

Use two requested colors for a gradient. Read both values back and inspect a 3D
capture. After switching layouts, re-resolve widgets; do not reuse a deleted
widget or assume a named view is currently present. Layout, background, slice
plane visibility and camera changes should preserve volume and streamline data.

## Volumes, surfaces, segments and fibers

- For grayscale maps inspect actual finite values and chosen window/level.
  Empty-looking display may reflect the window, active layer, slice location or
  visibility rather than empty data. Do not modify quantitative voxels to improve
  contrast. Color tables are display choices.
- For segments inspect selected IDs, 2D/3D visibility and fill/outline opacity.
  Creating a closed-surface representation is not the same as altering labels.
- For surfaces/fibers inspect display nodes, representation, opacity, clipping,
  camera and per-view visibility. Fit the camera only when appropriate.
- A fiber bundle may display only a subsample. Inspect the underlying polydata
  count separately from display fraction; sparse rendering is not proof of few
  computed fibers. Report actual orientation or solid-color settings.

For module-specific controls read [display modules](../modules/display.md) (`code_templates/modules/display.md`).
Do not call an unknown method merely because its name sounds plausible.

## Evidence and limits

Read back active layers, changed values and view state. Capture after rendering
settles: application captures include controls; slice/3D captures focus on the
display. Some capture options change the camera or slice position; record this.

Use `view_image` for actual pixels, not just a saved path; see
[visual checks](vision.md) (`code_templates/topics/vision.md`). Missing, unsupported
or stale images cannot verify the current display.

Once requested content is visible and state checks pass, save requested outputs
and finish. Repeat a visual check only to resolve a concrete defect in the
requested result. Do not keep tuning camera angles, colors, line widths or
unrequested ROI surfaces. Cosmetic preferences are not failed acceptance checks.
