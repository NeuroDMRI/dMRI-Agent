# 按标签遮罩标量体 · Mask Scalar Volume

> 保留标签图中某个值对应的原图强度，并替换其他区域。

<!-- match: 掩膜外置零 用标签遮罩 保留区域灰度 去掉背景 mask scalar volume -->

**输入与结果**　标量体、同网格标签图、选定标签值 → 新的标量体。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `MaskScalarVolume`。常用字段有 `InputVolume`、`MaskVolume`、`OutputVolume`、`Label`、`Replace`。按当前检查结果区分输入、参数和输出。

**面板操作**　若输入是 Segmentation，先按源体参考网格导出标签图。选择实际标签值和替换值，输出到新体。

**结果检查**　检查掩膜内原值、掩膜外替换值与边界位置。核对输入体和标签图空间一致。

**容易混淆**　标签值不能用颜色或段名代替。填 0 在不同模态含义不同。多个重叠 Segment 转单层标签前需明确冲突处理。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[管理分割与格式转换](Segmentations.md) · [编辑分割](SegmentEditor.md) · [按参考体重采样](ResampleScalarVectorDWIVolume.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/maskscalarvolume.html) · [返回手册](../../PROTOCOL.md)
