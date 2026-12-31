# 体绘制 · Volume Rendering

> 直接显示体数据的三维外观，用预设、透明度和 ROI 排查遮挡。

<!-- match: 体绘制 体渲染 直接看三维 渲染 骨预设 透明 传递函数 不分割看3D 只看骨头 仅显示 裁剪显示 ROI裁剪 -->

**输入与结果**　标量体、显示预设、可选 ROI → 体绘制显示节点和传递函数。

**面板操作**　选择 Volume，打开眼睛，选 Preset 后调 Shift。需要局部观察时启用 ROI 裁剪并检查另一个角度。

**Slicer 5.12.3 Python 实测入口**　在混合模式按实际 MRML ID 取标量体 `volume`，预先核实 `presetName`。直接创建已挂接的显示节点。

```python
logic = slicer.modules.volumerendering.logic()
dn = logic.GetFirstVolumeRenderingDisplayNode(volume)  # 必须传 volume
if dn is None:
    dn = logic.CreateDefaultVolumeRenderingNodes(volume)
assert dn.GetVolumeNodeID() == volume.GetID()
prop = dn.GetVolumePropertyNode()
preset = logic.GetPresetByName(presetName)  # 已核实适用名称
assert prop and preset
dn.SetFollowVolumeDisplayNode(False)
prop.Copy(preset)  # 只复制到目标的专用 Property 节点
dn.SetVisibility3D(True)
dn.SetVisibility(True)
widget = slicer.app.layoutManager().threeDWidget(0)  # 已确认可见视图
view = widget.threeDView()
assert dn.IsDisplayableInView(widget.mrmlViewNode().GetID())
view.resetFocalPoint()
view.forceRender()
slicer.app.processEvents()
```

预设如 `CT-Coronary-Arteries-3`、`CT-Soft-Tissue`、`MR-Default`、`MR-T2-Brain`。从 `logic.GetPresetsScene().GetNodesByClass("vtkMRMLVolumePropertyNode")` 取各 `GetName()`。已有显示与共用 Property 先核对。用 `volume.GetNthDisplayNode(i)` 枚举；原体、去骨灰度体和标签图需分别识别，隐藏时只改目标体绘制显示。

**更多实测接口**　`slicer_manual(module="VolumeRendering", section="Crop ROI")` 截断显示；`section="Transfer functions"` 调传递函数。异常前的语句可能已生效，重试先读节点状态。

**结果检查**　回读体引用、Property、可见性、有效视图与 ROI，观察三维视图并比较原体几何、体素。独立分割、网格与体积需另有产物。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[裁剪与调整采样网格](CropVolume.md) · [编辑分割](SegmentEditor.md) · [从连续灰度取等值面](GrayscaleModelMaker.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/volumerendering.html) · [返回手册](../../PROTOCOL.md)

## Crop ROI · 三维截断与 ROI

<!-- match: 前方截断 切掉前面 体绘制ROI 显示截断 croppingEnabled MarkupsROI SetInsideOut GetRASBounds -->

**适用**　已启用目标体的 Volume Rendering，需要局部观察或隐藏遮挡。仅操作已有目标体的专用显示节点及独立 ROI。

**Slicer 5.12.3 Python 实测**　`dn`、`volume`、`view` 已按模块首页取到。先读空间范围。示例适用于无父变换的图像和 RAS 轴对齐 ROI，正 RAS Y 为前方。`cut_y` 是结合切片和三维视图确认的截断位置，单位 mm，不能套用书中数值。

```python
import numpy as np
bounds = [0.0] * 6
volume.GetRASBounds(bounds)  # xmin,xmax,ymin,ymax,zmin,zmax
lo, hi = np.array(bounds[::2]), np.array(bounds[1::2])
assert lo[1] < cut_y < hi[1]
hi[1] = cut_y
roi = slicer.mrmlScene.AddNewNodeByClass(
    "vtkMRMLMarkupsROINode", "Display crop")
roi.CreateDefaultDisplayNodes()
roi.SetCenter(*((lo + hi) / 2))
roi.SetSize(*(hi - lo))
roi.SetInsideOut(True)  # 5.12.3 体绘制保留 ROI 内部
roi.SetDisplayVisibility(False)  # 隐藏框，裁剪仍启用
dn.SetAndObserveROINodeID(roi.GetID())
dn.SetCroppingEnabled(True)
view.forceRender()
slicer.app.processEvents()
assert dn.GetMarkupsROINode().GetID() == roi.GetID()
__execResult = {"crop": bool(dn.GetCroppingEnabled()),
                "roi": roi.GetID(), "center": list(roi.GetCenter()),
                "size_mm": list(roi.GetSize()),
                "inside_out": bool(roi.GetInsideOut())}
```

若需要按采集轴旋转 ROI，使用 `volume.GetIJKToRASMatrix(matrix)`，以 `slicer.util.arrayFromVTKMatrix(matrix)` 转 NumPy，数组索引顺序 `k,j,i`。ROI 的方向矩阵列归一化去掉体素间距，平移设为中心 mm，使用 `roi.SetAndObserveObjectToNodeMatrix(matrix4x4)` 与毫米尺寸。父变换另查世界坐标。世界尺寸可 `size = [0.0]*3; roi.GetSizeWorld(size)` 读回，`GetRASBounds` 同样写入输出容器；`GetMarkupsROINode()` 初始可为空。隐藏 ROI 框保留显示节点关联。

**复核**　关闭或打开该 `dn.SetCroppingEnabled(False/True)`，同视角对照。检查原体不变及截断方向、范围。需要变换视角时从 `view.cameraNode().GetCamera()` 取相机。最后观察 `slicer_observe(view="3D")` 或用 `mcp_slicer_execute_python_code(preview="3D")` 查看本次视图。截图工具 `view_type="3d"`。

## Transfer functions · 不透明度、颜色与材质

<!-- match: 标量不透明度 梯度不透明度 颜色传递函数 灰度预设 CT-Soft-Tissue GetNodeValue vtkVolumeProperty -->

**Slicer 5.12.3 Python 实测**　`prop` 为目标 `dn.GetVolumePropertyNode()`，复制适用预设后通过底层 vtkVolumeProperty 读取。标量与梯度不透明度缓冲区为 4 个浮点数，颜色为 6 个。返回值是状态码，数据写入第二个参数。

```python
vp = prop.GetVolumeProperty()
def read_points(function, width):
    if function is None:
        return []
    result = []
    for i in range(function.GetSize()):
        row = [0.0] * width
        function.GetNodeValue(i, row)
        result.append(row)
    return result
__execResult = {
    "range": list(prop.GetEffectiveRange()),
    "scalar": read_points(vp.GetScalarOpacity(0), 4),
    "gradient": read_points(vp.GetGradientOpacity(0), 4),
    "rgb": read_points(vp.GetRGBTransferFunction(0), 6),
    "interpolation": vp.GetInterpolationType(),
    "shade": vp.GetShade(0), "ambient": vp.GetAmbient(0),
    "diffuse": vp.GetDiffuse(0), "specular": vp.GetSpecular(0)}
```

标量行前两项是灰度与不透明度，梯度行是梯度幅值与不透明度，0 至 1，随后是中点与锐度。颜色行是灰度、R、G、B、中点、锐度。`GetNodeValue(i, row)` 必须传输出数组；插值、光照用 `vp`，颜色取 `GetRGBTransferFunction(0)`。`__execResult` 仅返回普通数据。

**按输入调整**　先读实际强度范围与组织分布，确认 `volume` 是目标灰度体。去骨 CT 示例若背景为 −1000 HU、组织主要在 −80 至 159 HU，可在 `CT-Soft-Tissue` 预设基础上调整 `vp.GetScalarOpacity(0)`，如 `f.RemoveAllPoints()` 后添加经核实的点 `f.AddPoint(gray, opacity)`，保持外部背景透明。此示例的范围来自公开样例局部掩膜，MRI 或其他 CT 需重选。颜色点用 `vp.GetRGBTransferFunction(0).AddRGBPoint(gray,r,g,b)`；材质用 `vp.SetInterpolationTypeToLinear()`、`vp.ShadeOn()` 等。修改后 `prop.Modified()`，刷新视图并与源体和掩膜对照。

**排障顺序**　体引用、目标视图、可见性、Property 与非零不透明度、ROI、相机。`CreateVolumeRenderingDisplayNode()` 后单独 `UpdateDisplayNodeFromVolumeNode` 可能未挂接体；应用首页组合接口。查看 `volume.GetNthDisplayNodeID(i)`，`GetDisplayNodeID()` 无索引。`dn.GetVolumeNodeID()` 应为目标体，`GetMarkupsROINode()` 按关联读取 ROI。更改预设后立即观察，失败先读状态。
