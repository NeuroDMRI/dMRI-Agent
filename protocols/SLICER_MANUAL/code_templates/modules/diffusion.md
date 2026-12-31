# Diffusion module semantics

## Locate the input and the installed module

When the request refers to data already loaded in Slicer, inspect the scene
first. Identify `vtkMRMLDiffusionWeightedVolumeNode`,
`vtkMRMLDiffusionTensorVolumeNode`, `vtkMRMLLabelMapVolumeNode` and
`vtkMRMLScalarVolumeNode` separately, and record the actual input node IDs.
Use a file converter only when the source format requires it. A loaded tensor
or DWI in the scene is a usable input to the corresponding CLI.

The commands below were exercised with Slicer 5.12.3 and the installed
SlicerDMRI extension. Inspect the actual module/schema on another installation.

## DWIToDTIEstimation

Purpose: fit a diffusion tensor and associated outputs from eligible DWI.
Resolve the DWI and mask in the same current scene/space. Inspect fields for
input DWI, optional mask, output tensor/baseline, estimation method and negative-
eigenvalue handling. Use actual schema names and enum values. Choices such as
least-squares/weighted fitting are scientific parameters governed by the selected
Protocol, not display preferences.

The backend may generate a mask when omitted. Record its actual source and
geometry. Do not claim that mask generation is an implicit algorithm default
without observing that behavior. Verify output classes, geometry and values.

The installed module identifier is `DWIToDTIEstimation` (Python
`slicer.modules.dwitodtiestimation`, GUI **Diffusion Tensor Estimation**).
Book case 3.3 uses these CLI parameters with the existing DWI and actual labelmap
IDs. Create a distinct tensor and scalar baseline node before the run.

```python
tensor = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLDiffusionTensorVolumeNode", "DTI")
fitBaseline = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "FitBaseline")
cli = slicer.cli.runSync(slicer.modules.dwitodtiestimation, None, {
    "inputVolume": dwi.GetID(),
    "inputMaskVolume": brainMask.GetID(),
    "outputTensor": tensor.GetID(),
    "outputBaseline": fitBaseline.GetID(),
    "estimationMethod": "WLS",
    "ShiftNegativeEigenvalues": True,
})
assert cli.GetStatusString() == "Completed", cli.GetErrorText()
```

Use `slicer.util.arrayFromVolume(tensor)` to check the KJI × 3 × 3 tensor
array after completion. Verify the mask and DWI dimensions, IJK-to-RAS
matrices and parent transforms before fitting.

## DiffusionTensorScalarMeasurements

Purpose: derive a selected scalar from a tensor volume. FA, diffusivity measures
and other operations are not interchangeable. Select the installed operation
enumeration, tensor input and appropriate output type. A DWI node cannot replace
the tensor merely because both contain diffusion-related data.

The fitting method was chosen upstream; scalar generation does not repair a
failed tensor fit. Verify finite values and a task-appropriate range. Window/
level and color display affect presentation, not quantitative voxels.

The interface title is **Diffusion Tensor Scalar Maps**. Its actual CLI
identifier in Slicer 5.12.3 is `DiffusionTensorScalarMeasurements` (Python
`slicer.modules.diffusiontensorscalarmeasurements`). For a module-tool schema
query use `module="DiffusionTensorScalarMeasurements"` or its lowercase
identifier. The fields are `inputVolume` (tensor node), `outputScalar`
(new scalar node) and `operation`. `FractionalAnisotropy` and
`MeanDiffusivity` are distinct enum values. Run them separately when both
outputs are requested.

```python
outputs = {}
for name, operation in (("FA", "FractionalAnisotropy"),
                        ("MD", "MeanDiffusivity")):
    scalar = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", name)
    cli = slicer.cli.runSync(slicer.modules.diffusiontensorscalarmeasurements, None, {
        "inputVolume": tensor.GetID(),
        "outputScalar": scalar.GetID(),
        "operation": operation,
    })
    assert cli.GetStatusString() == "Completed", cli.GetErrorText()
    outputs[name] = scalar
```

Verify finite scalar arrays, tensor-matched geometry, FA in [0, 1] and the
diffusivity unit inherited from the fitted tensor and source b-value units.
For a requested FA overlay on baseline, set the actual baseline as background
and the new FA as foreground, for example
`slicer.util.setSliceViewerLayers(background=baseline, foreground=outputs["FA"], foregroundOpacity=0.5)`.
For a point measurement, use the same physical coordinate in both volumes and
record IJK, RAS, scalar value and unit. NumPy access through `arrayFromVolume`
is indexed `[k, j, i]`, whereas a volume coordinate is `(i, j, k)`. A coordinate
from `numpy.argwhere` is already in KJI order. For a point chosen in a valid
brain region, convert with the actual IJK-to-RAS matrix, which preserves the
signed directions and origin:

```python
# k, j, i are the selected NumPy indices in the FA array.
import vtk
matrix = vtk.vtkMatrix4x4()
outputs["FA"].GetIJKToRASMatrix(matrix)
ras = matrix.MultiplyPoint((i, j, k, 1.0))[:3]
faValue = float(slicer.util.arrayFromVolume(outputs["FA"])[k, j, i])
for name in slicer.app.layoutManager().sliceViewNames():
    node = slicer.app.layoutManager().sliceWidget(name).mrmlSliceNode()
    node.JumpSliceByCentering(*ras)
```

For a parent-transformed volume, convert the local RAS point into world RAS
before moving the views. Verify that anatomical structures and the overlay are
actually visible after centering, including when the selected dataset has
flipped or oblique axes.

## DiffusionWeightedVolumeMasking

Purpose: generate a mask from diffusion data using that module's method. Inspect
its required input/output fields, masking controls and any baseline output.
Check nonempty, plausible support in the DWI reference space. A nonempty mask
alone does not establish anatomical quality.

The installed identifier is `DiffusionWeightedVolumeMasking` (Python
`slicer.modules.diffusionweightedvolumemasking`, GUI **Diffusion Brain Masking**).
For case 3.2, create one `vtkMRMLScalarVolumeNode` for the baseline and one
`vtkMRMLLabelMapVolumeNode` for the mask. Its parameter names are
`inputVolume`, `outputBaseline`, `thresholdMask`,
`baselineBValueThreshold` and `removeIslands`. A threshold of 100 and
`removeIslands=True` match the book example when the source b-value distribution
supports that selection. Confirm the actual low-b baseline mean and number of
nonzero foreground voxels after the CLI completes, then show the baseline as
background with the mask as label for a spatial check. For fresh scene outputs pass
`{"outputBaseline":"new:ScalarVolume","thresholdMask":"new:LabelMapVolume"}`
to `run_slicer_module`. Check the returned classes before using the mask.

## Dependencies and next reads

For input representation/conversion use [diffusion operations](../topics/diffusion.md) (`code_templates/topics/diffusion.md`).
For a visible parameter panel use [foreground operations](../topics/foreground.md) (`code_templates/topics/foreground.md`).
Use named installed schema queries for exact controls; do not read the whole
manual to find one option. Follow DMRI_METRICS or the explicitly selected
scientific pipeline when carrying out a broader processing task.
