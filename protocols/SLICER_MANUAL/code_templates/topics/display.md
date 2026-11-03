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

After a display operation read back the active node/layers, changed values and
view state. Use `mcp_slicer_capture_screenshot` only when an image is relevant.
Its application capture can include module controls; slice/3D captures focus on
the display. Some screenshot options change slice position or camera: record
that effect. Wait for rendering to settle and avoid unnecessary view changes.

A saved screenshot path is not model image input. Use `view_image` to attach
pixels to a supported model; follow [visual checks](vision.md) (`code_templates/topics/vision.md`)
when appearance matters. An old image describes its captured state, not the
current view after later edits. A missing or unsupported image is not a successful
visual inspection.
