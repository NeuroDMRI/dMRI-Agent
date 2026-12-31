# 切片叠加与三维视图 · View Controllers

> 在同一位置切换前景、背景、透明度、联动和切片显示。

<!-- match: 前景 背景 透明度 叠加 对比 视图 联动 四视图 3D里显示切片 overlay foreground 切片消失 比例尺 标尺 ruler scale-bar -->

**输入与结果**　可见视图和目标图层 → 切片合成、视图布局或显示状态。

**先查接口**　用布局管理器找命名视图，在对应 `vtkMRMLSliceCompositeNode` 查询背景、前景、标签和不透明度。只改目标视图，全局设置前确认联动意图。

**比例尺 Python 实测**　`sn = slicer.app.layoutManager().sliceWidget("Red").mrmlSliceNode()`，`sn.SetRulerType(sn.RulerTypeThick)`，可选 `sn.SetRulerColor(sn.RulerColorWhite)`。回读 `GetRulerType()`、`GetRulerEnabled()` 和当前背景体；显示效果与单位核验见 `slicer_manual(module="ViewControllers", section="Ruler")`。3D 标尺需要正交投影。精确两点距离查 Markups 的 Line measurement。

**面板操作**　选 Red、Yellow 或 Green，在切片控制器选择背景和前景，调整前景透明度。需要时开启切片在 3D 中显示。

**结果检查**　回读实际图层 ID、联动与不透明度，比较相同世界位置。切换布局后重取视图。

**容易混淆**　前景会遮挡底图，标签和 Segmentation 还有各自的显示状态。调整叠加不会配准两幅图。

**受限图形模式**　仅支持工具声明中的布局、切片、缩放与旋转。

**关联模块**　[检查源体和窗宽窗位](Volumes.md) · [多体并排比较](CompareVolumes.md) · [斜切与切面方向](Reformat.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/viewcontrollers.html) · [返回手册](../../PROTOCOL.md)

## Ruler · 打开视图比例尺并核对刻度

<!-- match: 打开比例尺 显示比例尺 影像比例尺怎么看 尺子 刻度线 RulerTypeThick RulerTypeThin -->

**Slicer 5.12.3 Python 实测**　比例尺属于视图节点。选择要显示的切片，核对当前背景体具有可靠空间标定。以下示例为 Red，按需对 Green/Yellow 各执行一次。

```python
lm = slicer.app.layoutManager()
widget = lm.sliceWidget("Red")
sn = widget.mrmlSliceNode()
composite = widget.mrmlSliceCompositeNode()
assert composite.GetBackgroundVolumeID()
sn.SetRulerType(sn.RulerTypeThick)
sn.SetRulerColor(sn.RulerColorWhite)
slicer.app.processEvents()
__execResult = {"view": sn.GetName(), "background": composite.GetBackgroundVolumeID(),
                "ruler": sn.GetRulerTypeAsString(sn.GetRulerType()),
                "color": sn.GetRulerColorAsString(sn.GetRulerColor()),
                "enabled": bool(sn.GetRulerEnabled())}
```

`RulerTypeThin` 为细标尺，`RulerTypeNone` 为关闭。直接用枚举常量或带参数的 `GetRulerTypeAsString`、`GetRulerColorAsString` 读回，颜色数值 0 在本版可对应 White。启用状态与非 None 类型一起核验。布局管理器使用 `sliceWidget(name)`、`threeDWidget(i)`、`threeDViewCount`，按实际可见视图选择。三维标尺时设置对应 `vtkMRMLViewNode.SetRenderMode(viewNode.Orthographic)` 后再启用同类 Ruler 属性。

**结果和交付**　观察打开比例尺的视图，刻度通常在底部。应用程序截图或完整布局例如 `ScreenCapture.ScreenCaptureLogic().captureImageFromView(None, path)` 可查看长度文字。单一 VTK 切片视图的捕获图可能只带白色刻度线。此时从完整视图读单位及总长度，不反复裁剪刻度像素。总长度标签除以间隔数为每格距离；缩放后重新读标签，不以图像像素数当作毫米。手工比例尺适于估测，精确距离另用 Line。完成显示和回读后报告当前视图与读法即可。
