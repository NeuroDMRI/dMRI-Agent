# 管理分割与格式转换 · Segmentations

> 管理分段、显示方式和表示形式，在分割、标签图与模型之间导入导出。

<!-- match: 转换标签图 labelmap 转分割 分割转模型 导出模型 导出STL STL OBJ 分段复制 分割不见 3D透明度 闭合表面 -->

**输入与结果**　Segmentation、标签体或模型，必要时加参考体 → 新的表示、场景节点或另行授权的文件。

**先查接口**　用 `slicer.modules.segmentations.logic()` 的 `ImportLabelmapToSegmentationNode`、`ExportSegmentsToLabelmapNode` 等接口。用 `CreateClosedSurfaceRepresentation()` 生成表面后查显示节点。

**Slicer 5.12.3 Python 实测**　按 ID 选择 `vtkMRMLSegmentationNode` 和参考源体 `reference`，用 `node.GetSegmentation()` 取得分段容器。`GetNthSegmentID(i)` 取得实际 ID，`GetSegment(sid)` 取得分段及 `GetName()`、`GetColor()`。`slicer.util.getNodesByClass("vtkMRMLSegmentationNode")` 返回节点列表，`slicer.util.getNodes("*")` 返回字典，遍历节点需 `.values()`。用 `slicer.util.arrayFromSegmentBinaryLabelmap(node, sid, reference)` 在参考体网格读取 k,j,i 掩膜。修改时新建分割与新段，`slicer.util.updateSegmentBinaryLabelmapFromArray(mask, copy, newSid, reference)` 写副本。需要复制现有分段、去除游离支撑条时读 `slicer_manual(module="Segmentations", section="Detached supports")` 的实测代码。

**面板操作**　在 Representations 查看数据来源。按需复制或移动分段。Export/import 指定方向、目标类型、分段列表、参考体，再核对新节点。写文件前另选格式和位置。

**结果检查**　核对 ID、分段数、标签值、重叠处理、参考网格、变换及表面单元数。需要可继续编辑时保留原分割。

**容易混淆**　单一标签图无法原样表示多个重叠标签。场景内导出不等于文件已保存。普通网格也不保留全部分割元数据。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[编辑分割](SegmentEditor.md) · [查看与管理表面模型](Models.md) · [统计分割指标](SegmentStatistics.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/segmentations.html) · [返回手册](../../PROTOCOL.md)

## Detached supports · 清除分割副本的游离支撑条

<!-- match: 现有分割副本 三处游离支撑条 复制后去游离块 existing segmentation copy DetachedSupports -->

**适用**　混合模式已有明确的头部分段、参考源体 `reference`，并已核对两者空间。以下为已确认的同网格、无父变换样例。

```python
import numpy as np
from scipy import ndimage as ndi
seg = original.GetSegmentation()
oldSegment = seg.GetSegment(sid)  # 实际 segment ID
assert oldSegment
before = slicer.util.arrayFromSegmentBinaryLabelmap(
    original, sid, reference).astype(bool)
labels, _ = ndi.label(before)  # 六邻接
sizes = np.bincount(labels.ravel())
sizes[0] = 0
boxes = ndi.find_objects(labels)
__execResult = [{"label": int(i), "voxels": int(sizes[i]),
                 "box_kji": [[s.start, s.stop] for s in boxes[i-1]]}
                 for i in np.argsort(sizes[1:])[-10:][::-1]+1]
```

从切片和三维视图核对这些连通块的位置与主体范围，确认要保留的 `headID`。保留最大块须先确认没有应保留的分离组织。若支架与主体相连，转局部剪切，单次连通筛选只能分离独立部分。

**仅在头部确为最大块时使用原生 Islands**。建立独立副本并绑定专用编辑器，不使用只操作观察背景自有草稿的 `sa.segment_editor(frame)` 改既有分割。

```python
assert headID == int(sizes.argmax()) and sizes[headID] > 0
scene = slicer.mrmlScene
copy = scene.AddNewNodeByClass("vtkMRMLSegmentationNode", "Cleaned head copy")
copy.CreateDefaultDisplayNodes()
copy.SetReferenceImageGeometryParameterFromVolumeNode(reference)
newSid = copy.GetSegmentation().AddEmptySegment("", oldSegment.GetName(),
                                              oldSegment.GetColor())
slicer.util.updateSegmentBinaryLabelmapFromArray(
    before.astype(np.uint8), copy, newSid, reference)
editor = slicer.qMRMLSegmentEditorWidget()
param = scene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
try:
    editor.setMRMLScene(scene)
    editor.setMRMLSegmentEditorNode(param)
    editor.setSegmentationNode(copy)
    editor.setSourceVolumeNode(reference)
    editor.setCurrentSegmentID(newSid)
    param.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteNone)
    editor.setActiveEffectByName("Islands")
    effect = editor.activeEffect()
    effect.setParameter("Operation", "KEEP_LARGEST_ISLAND")
    effect.setParameter("MinimumSize", "1")
    effect.self().onApply()
finally:
    editor.setActiveEffectByName("")
    editor.setMRMLScene(None)
    editor.deleteLater()
    scene.RemoveNode(param)
copy.CreateClosedSurfaceRepresentation()
after = slicer.util.arrayFromSegmentBinaryLabelmap(copy,newSid,reference)>0
assert np.array_equal(after, labels == headID)
assert np.array_equal(before, slicer.util.arrayFromSegmentBinaryLabelmap(original,sid,reference)>0)
__execResult = {"copy_id": copy.GetID(), "segment_id": newSid,
                "before": int(before.sum()), "after": int(after.sum()),
                "removed": int((before & ~after).sum())}
```

检查新段表面、三维可见性和实际切片叠加。可暂时隐藏经确认的原分割以观察副本，保留原分段。公开 CT 教学对照三个离散侧条完全去除且主体掩膜逐体素保留，仍连通主体的侧方结构需另行处理。若要保留多个已确认连通区，可由 `np.isin(labels, keepIDs)` 生成独立掩膜并写入副本，按同样方式逐体素复核。
