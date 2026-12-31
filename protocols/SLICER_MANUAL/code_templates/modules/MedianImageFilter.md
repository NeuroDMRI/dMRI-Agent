# 中值滤波 · Median Image Filter

> 在逐轴邻域内抑制离群灰度与孤立亮暗点。

<!-- match: 中值滤波 椒盐噪声 离群值 去噪 median filter -->

**输入与结果**　灰度体和邻域设置 → 去噪副本。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `MedianImageFilter`。常用字段有 `inputVolume`、`outputVolume`、`neighborhood`。按当前检查结果区分输入、参数和输出。

**面板操作**　确认当前版本各轴邻域参数，按像素间距评估作用范围。厚层图像谨慎设置穿层方向。

**结果检查**　比较异常点是否减少、连续边缘和小结构是否保留，确认原体不变。

**容易混淆**　孤立亮点也可能是有意义结构。需要删除二值掩膜的独立碎片时改查 Islands。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[高斯平滑体数据](GaussianBlurImageFilter.md) · [编辑分割](SegmentEditor.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/medianimagefilter.html) · [返回手册](../../PROTOCOL.md)
