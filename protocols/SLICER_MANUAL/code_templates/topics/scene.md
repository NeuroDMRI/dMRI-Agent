# Scene identity and data I/O

## Inspect only the relevant data

Use `mcp_slicer_list_nodes` with the relevant classes or names. Read the smallest
set sufficient for the task. Keep exact returned IDs; names can be duplicated.
Do not rebuild or clear the scene to simplify discovery.

Common representations differ:

| Data | Typical node class |
|---|---|
| Scalar image (FA, b0, anatomy) | vtkMRMLScalarVolumeNode |
| DWI with diffusion metadata | vtkMRMLDiffusionWeightedVolumeNode |
| Tensor volume | vtkMRMLDiffusionTensorVolumeNode |
| Integer label image | vtkMRMLLabelMapVolumeNode |
| Editable segments | vtkMRMLSegmentationNode |
| Surface | vtkMRMLModelNode |
| Streamlines | vtkMRMLFiberBundleNode (SlicerDMRI) |
| Spatial mapping | Transform node, linear or nonlinear |

A scalar 4D image is not necessarily a diffusion-aware DWI node. A segmentation
node is not a labelmap volume. A model containing lines is not automatically a
usable FiberBundle node. Use the requested module's actual type contract.

## Load or save

Use existing scene I/O tools; load a tractogram with `mcp_slicer_load_tractography`.
For other known formats use the appropriate `slicer.util.load...` helper through
small scene glue. Inspect returned node types and geometry, including any parent
transform. Prefer existing valid nodes over loading another copy.

For NIfTI DWI plus bval/bvec, follow [diffusion operations](diffusion.md) (`code_templates/topics/diffusion.md`). For
DICOM or conversion controls use [I/O modules](../modules/io.md) (`code_templates/modules/io.md`). Do not read
medical binary data with `read_file` or manually reconstruct diffusion metadata.

Save each requested derivative to an explicit output path with its appropriate
writer. A true writer return must be followed by an existence/readability check
appropriate to the output. A screenshot does not replace the underlying data.
If the task asks only for display/explanation, saving extra files is unnecessary.

For "let a colleague reopen this view", prefer a scene bundle (`.mrb`) using
the documented `slicer.util.saveScene(output_path)` interface: it packages scene
and data, unlike a bare `.mrml` reference file. Verify the saved archive and
required extensions. A reopen test must use a separate test session, not clear
or replace the user's working scene. A scene bundle may retain identifying
metadata; saving it locally does not imply sending it to someone else.

## References across steps

Use `node:<ID>` in structured runner inputs where expected. In Slicer Python use
`slicer.mrmlScene.GetNodeByID(the_id)` and check for None. Node IDs are session-
local; after reopening a saved scene resolve identities again from authorized
inputs and provenance, rather than trusting old IDs.
Scene-tool calls do not share ordinary Python variables. Resolve saved node IDs
again in each call; do not rely on a variable created by an earlier call.
The execution wrapper also separates top-level locals from globals. For code
with helper functions or comprehensions that use local variables, put the work
and its imports inside one function, then set `__execResult = that_function()`.
This gives nested expressions a consistent Python scope without changing the
shared Slicer namespace.

Record subject/session, source file if known, space, transform, class and intended
role for each selected node. Missing provenance is uncertainty, not permission
to borrow another subject's data. For alignment checks read
[spatial relationships](spatial.md) (`code_templates/topics/spatial.md`); for presentation read [display](display.md) (`code_templates/topics/display.md`).
