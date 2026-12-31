# 检查源体和窗宽窗位 · Volumes

> 检查标量范围、体素大小与方向，调整切片灰度显示。

<!-- match: 窗宽 窗位 脑窗 骨窗 window level CT-Brain 灰度 方向 体素间距 背景太亮 饱和 看不清 -->

**输入与结果**　已加载的标量体 → 网格和强度元数据，或更新后的显示节点。

**先查接口**　用 `GetImageData().GetScalarRange()`、`GetSpacing()`、IJK→RAS 矩阵及父变换检查数据。需要固定窗时先关 AutoWindowLevel，再 `SetWindowLevel`。可用 Volumes logic 的 `ApplyVolumeDisplayPreset`。

**面板操作**　Active Volume 选源体，在 Display 设预设或手调窗口，在 Volume Information 对照方向和间距。

**结果检查**　回读显示节点的 Window、Level 与原始范围。切到目标视图核对背景和前景。

**容易混淆**　窗宽窗位改变屏幕灰度，阈值分割读取源体强度。原始值是否为 HU 另行核实。不要为了调整亮度更改体素或方向。

**受限图形模式**　头颅 CT 脑窗预设受限开放。普通显示窗口可用 slicer_view。

**扩散张量图符**　请按需调用 `slicer_manual(module="Volumes", section="Tensor glyphs")`，查看实际 DTI 切片图符及参数检查。

**从张量生成标量体**　请调用 `slicer_manual(module="Volumes", section="Tensor scalar maps")` 确认 FA/MD 实际计算模块和对应叠加方式。

**关联模块**　[切片叠加与三维视图](ViewControllers.md) · [编辑分割](SegmentEditor.md) · [体绘制](VolumeRendering.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/volumes.html) · [返回手册](../../PROTOCOL.md)

## Tensor glyphs · 扩散张量切片图符（Slicer 5.12.3）

<!-- match: DTI 张量 图符 张量方向 glyph GlyphsOnSlices Glyphs on Slices 张量切片 椭球 -->

源体为有实际张量数组的 `vtkMRMLDiffusionTensorVolumeNode`。先在 Volumes 中选中该张量作为 Active Volume，并将其置于目标切片图层。实机验证的路径是将 DTI 作为背景，Scalar Mode 选 FA，展开 Glyphs on Slices Display。若只看 Red，启用该切片的图符，设置 Major、Lines/Ellipsoids/Tubes、颜色、间距、尺度和透明度。

本机 Python 路径如下。`tensor` 是已核查的 DTI 节点，`Red` 为示例切片，尺度使用已在界面范围内验证的数值。

```python
tensor.CreateDefaultDisplayNodes()
display = tensor.GetDisplayNode()
display.SetAndObserveColorNodeID("vtkMRMLColorTableNodeGrey")
display.SetScalarInvariantToFractionalAnisotropy()
display.AddSliceGlyphDisplayNodes(tensor)
slicer.util.setSliceViewerLayers(background=tensor, foreground=None, label=None)
slicer.util.selectModule("Volumes")
slicer.modules.volumes.widgetRepresentation().setEditedNode(tensor, "", "")

for index in range(tensor.GetNumberOfDisplayNodes()):
    glyph = tensor.GetNthDisplayNode(index)
    if not glyph.IsA("vtkMRMLDiffusionTensorVolumeSliceDisplayNode"):
        continue
    properties = glyph.GetDiffusionTensorDisplayPropertiesNode()
    properties.SetGlyphEigenvectorToMajor()
    properties.SetGlyphGeometryToLines()
    properties.SetColorGlyphBy(properties.ColorOrientation)
    properties.SetGlyphScaleFactor(150.0)
    glyph.SetColorModeToScalar()
    glyph.SetAndObserveColorNodeID("vtkMRMLColorTableNodeFullRainbow")
    glyph.SetOpacity(0.9)
    enabled = glyph.GetName() == "Red"
    glyph.SetVisibility(enabled)
    glyph.SetVisibility2D(enabled)

slicer.app.processEvents()
slicer.app.layoutManager().sliceWidget("Red").sliceView().forceRender()
```

回读目标切片的 `GetVisibility()`、`GetVisibility2D()`、图符属性及 `GetSliceOutputPolyData().GetNumberOfCells()`。只有图符节点或方向编码色图时，还需核实切片内实际图符几何。5.12.3 实测中只设置 `SetVisibility(1)` 可能仍无图符，切片二维可见性与 Volumes 当前张量绑定均需确认。若图符过密，使用 Glyphs on Slices 的 Spacing 控件（当前面板对象 `GlyphSpacingSliderWidget`），调整后重绘并检查同一位置。

若按案例 3.5 查看 FA 背景和方向彩色 DTI 前景，可在该张量已有显示属性时使用 `display.SetScalarInvariant(properties.ColorOrientation)` 并设置前景透明度。单独 FA/MD 体的计算见 [扩散模块](diffusion.md)。

## Tensor scalar maps · 生成 FA 和 MD 标量体

<!-- match: DiffusionTensorScalarMeasurements DiffusionTensorScalarMaps FA MD 弥散张量标量图 平均弥散率 各向异性 标量测值 -->

SlicerDMRI 的界面标题为 Diffusion Tensor Scalar Maps，5.12.3 实测内部模块标识 `DiffusionTensorScalarMeasurements`（Python `slicer.modules.diffusiontensorscalarmeasurements`）。先用实际 DTI 节点 ID 查询、执行该 CLI。参数 `inputVolume` 指向 DTI，`outputScalar` 指向独立新建的 `vtkMRMLScalarVolumeNode`，`operation` 分别取 `FractionalAnisotropy` 和 `MeanDiffusivity`。

如果用户需要 FA 叠加在基线上，实际基线为背景，FA 为前景，设置合理透明度并令切片居中在真实体素位置。NumPy 的 KJI 索引 `(k,j,i)` 进入 IJK-to-RAS 矩阵前须转为 `(i,j,k)`。回读 FA 数值时记录坐标与无量纲单位。MD 保留源张量扩散率单位。

更完整的已验证参数、两次独立计算和空间测值示例位于 SLICER_MANUAL `code_templates/modules/diffusion.md`（[扩散模块](diffusion.md)）。
