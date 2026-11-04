# Export a segment without changing its location

Use after resolving segment identity and reference space. Bind `seg`,
`segment_id` and `reference` to inspected scene nodes/IDs. Check that the reference
covers the required region; a fixed reference extent can crop an outside portion.

`ExportSegmentsToLabelmapNode` with a reference volume already accounts for the
relative transforms and assigns the reference volume's parent transform to the
output. Do not multiply the segmentation transform into the exported geometry
or attach it again. A different output parent from the segmentation is expected
when their reference spaces differ; it does not mean alignment was lost.

For one segment on the reference grid:

```python
import numpy as np
import slicer
import vtk

def export_region(seg, segment_id, reference):
    if seg.GetSegmentation().GetSegment(segment_id) is None:
        raise ValueError("Unknown segment ID")
    label = slicer.mrmlScene.AddNewNodeByClass(
        "vtkMRMLLabelMapVolumeNode", "Region selection label")
    ok = slicer.modules.segmentations.logic().ExportSegmentsToLabelmapNode(
        seg, [segment_id], label, reference,
        slicer.vtkSegmentation.EXTENT_REFERENCE_GEOMETRY)
    if not ok:
        raise RuntimeError("Segment export failed")
    actual = slicer.util.arrayFromVolume(label)
    expected = slicer.util.arrayFromSegmentBinaryLabelmap(
        seg, segment_id, reference)
    assert actual.any() and np.array_equal(actual > 0, expected > 0)
    assert label.GetTransformNodeID() == reference.GetTransformNodeID()
    matrices = []
    for node in (label, reference):
        matrix = vtk.vtkMatrix4x4()
        node.GetIJKToRASMatrix(matrix)
        matrices.append(slicer.util.arrayFromVTKMatrix(matrix))
    assert np.allclose(*matrices)
    return label

label = export_region(seg, segment_id, reference)
__execResult = {"label_id": label.GetID(),
                "values": np.unique(slicer.util.arrayFromVolume(label)).tolist(),
                "parent_transform": label.GetTransformNodeID()}
```

This preserves originals and checks both voxel membership and its mapping.
Inspect the exported foreground value before passing it to a selection module.
If a downstream tool cannot handle parent transforms, prepare a separate copy
with the mapping incorporated once and verify its world-space alignment.
Do not alter source headers or remove the original segmentation's transform.

Sources: [Slicer export examples](https://slicer.readthedocs.io/en/latest/developer_guide/script_repository/segmentations.html),
[export implementation](https://github.com/Slicer/Slicer/blob/main/Modules/Loadable/Segmentations/Logic/vtkSlicerSegmentationsModuleLogic.cxx).
