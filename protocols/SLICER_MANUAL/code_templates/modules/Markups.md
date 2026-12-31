# 点、线、曲线、平面与 ROI · Markups

> 把种子点、测量线、空间边界或参考平面保存在当前场景。

<!-- match: 标注 标记 标点 定位 种子点 fiducial ROI 感兴趣区 框选 长度 角度 距离 曲线 平面 markups -->

**输入与结果**　对应类型的 Markups 节点与世界坐标 → 带控制点和测量值的标记对象。

**先查接口**　按需选择 `vtkMRMLMarkupsFiducialNode`、Line、Curve、Plane 或 ROI 类型。用 `GetNthControlPointPositionWorld` 读取已定义点，需考虑父变换。

**Slicer 5.12.3 Python 实测**　用户已经标好两点时，按标签取真实世界 RAS 坐标，新增 `vtkMRMLMarkupsLineNode` 并在其显示节点启用 `SetPropertiesLabelVisibility(True)`，测线自身有 Length 标签。读取 `line.GetMeasurement("length").GetValue()` 和 `GetUnits()`。完整创建、按层居中与校验见 `slicer_manual(module="Markups", section="Line measurement")`。比例尺显示另外查 `slicer_manual(module="ViewControllers", section="Ruler")`。

**面板操作**　创建点列或测量对象，进入放置模式，在已核实的切面落点。切换正交切面校正，退出持续放置模式。

**结果检查**　核对点数、顺序、位置状态、世界 RAS 毫米、测量单位及所属源体。用于选岛前验证点在目标掩膜内。

**容易混淆**　像素、IJK、RAS 与外部 LPS 必须明确转换。三维屏幕点没有唯一深度。信息不足时请使用者在切片上标记。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[编辑分割](SegmentEditor.md) · [裁剪与调整采样网格](CropVolume.md) · [沿线采样灰度](LineProfile.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/markups.html) · [返回手册](../../PROTOCOL.md)

## Line measurement · 已知两点的世界距离与显示标注

<!-- match: 两点直线距离 测线长度 已标好的A和B Length测量属性 LineLengthWorld -->

**实测入口**　混合模式下 `fid` 是已确认的原始 Markups 节点。示例按明确的 A、B 标签从世界空间读回，保留原节点，新建无父变换测线。

```python
import math, vtk, numpy as np
assert fid.GetNumberOfDefinedControlPoints() == fid.GetNumberOfControlPoints()
def point(label):
    candidates = [i for i in range(fid.GetNumberOfControlPoints())
                  if fid.GetNthControlPointLabel(i) == label]
    assert len(candidates) == 1
    return tuple(fid.GetNthControlPointPositionWorld(candidates[0]))
a, b = point("A"), point("B")
expected = math.dist(a, b)
line = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsLineNode", "A-B")
line.CreateDefaultDisplayNodes()
line.AddControlPoint(vtk.vtkVector3d(*a), "A")
line.AddControlPoint(vtk.vtkVector3d(*b), "B")
display = line.GetDisplayNode()
display.SetVisibility(True)
display.SetVisibility2D(True)
display.SetVisibility3D(True)
display.SetPropertiesLabelVisibility(True)
display.SetPointLabelsVisibility(False)  # 原标注已有 A/B 标签时
display.SetTextScale(2.0)
line.SetLocked(True)
length = line.GetMeasurement("length")
assert length and length.GetUnits() == "mm"
assert math.isclose(length.GetValue(), expected, abs_tol=0.01)
__execResult = {"id": line.GetID(), "points_world_ras_mm": [a,b],
                "distance_mm": length.GetValue(), "unit": length.GetUnits(),
                "visible_2d": bool(display.GetVisibility() and display.GetVisibility2D()),
                "length_label": bool(display.GetPropertiesLabelVisibility())}
```

**定位视图**　直接用 `sn = slicer.app.layoutManager().sliceWidget("Red").mrmlSliceNode()`，`sn.GetSliceToRAS()` 返回矩阵。以第三列单位向量为切面法向：`normal = np.array([sn.GetSliceToRAS().GetElement(i,2) for i in range(3)])`，计算 `abs(np.dot(np.array(b)-a, normal/np.linalg.norm(normal)))`，接近零时两点可同时在该切面显示。用 `sn.JumpSliceByCentering(*((np.array(a)+b)/2))` 居中。若当前 Red 是斜切（Reformat），两点同世界 z 但不在该斜面，可选标准轴位 `sn.SetOrientationToAxial()` 再居中。任意三维斜距在三维视图核对。直接写 RAS Z 为斜切视图 offset 会错层。

**接口区别**　`GetSliceToRAS()`、`GetFieldOfView()` 返回对象/数组，`sliceLogic().GetSliceBounds(bounds)` 则写入六元数组。按 ID 或唯一名称取节点。测线由 `GetNthControlPointPositionWorld(i)` 与 `GetLineLengthWorld()` 可交叉核验，原生 Line 已含距离标签。单独 TextNode 只保存文本。

**结束复核**　刷新并查看当前切片或三维视图，确认线、长度标签与原点可见。临时隐藏测线后应恢复。报告真实数值及单位即可，读取测量属性和视图已满足时无需反复改相机或分析截图像素。
