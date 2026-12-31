# 按阈值替换体素值 · Threshold Scalar Volume

> 按原始灰度区间保留或替换强度，生成处理后的标量体。

<!-- match: 强度截断 阈值替换 阈值外置零 过滤体素 替换灰度 threshold scalar -->

**输入与结果**　标量体、阈值条件和替换值 → 新标量体。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `ThresholdScalarVolume`。常用字段有 `InputVolume`、`OutputVolume`、`ThresholdType`、`ThresholdValue`、`Lower`、`Upper`、`OutsideValue`、`Negate`。按当前检查结果区分输入、参数和输出。

**面板操作**　检查阈值模式。选择 Outside 时设置 Lower、Upper 和范围外填充值，另核对 Negate。需要新分割层时转 Segment Editor。

**结果检查**　在阈值下方、边界、区间内及上方读取输出，核实保留和替换关系及数据类型。

**容易混淆**　输出可能仍有许多不同灰度值。不要把灰度图直接当作二值分割，也不要使用屏幕亮度代替体素强度。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[编辑分割](SegmentEditor.md) · [按标签遮罩标量体](MaskScalarVolume.md) · [检查源体和窗宽窗位](Volumes.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/thresholdscalarvolume.html) · [返回手册](../../PROTOCOL.md)
