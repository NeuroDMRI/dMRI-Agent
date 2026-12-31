# 斜切与切面方向 · Reformat

> 沿任意平面观察体数据，检查斜切面与三维结构的关系。

<!-- match: 斜切 斜面 任意切面 任意平面 切片方向 旋转切面 正交 oblique MPR -->

**输入与结果**　切片节点、平面原点和正交方向 → 更新的切片视图。

**先查接口**　读取 `GetSliceToRAS()`。已知世界法向、横轴和原点时可用切片节点的 `SetSliceToRASByNTP`，检查轴向约定并保存原视图。

**面板操作**　选择目标 Slice，显示平面和交互部件。拖动平移或旋转手柄，回看另外两幅切面。

**结果检查**　核查法向、原点、朝向和所需结构的位置。重建视图后旧像素坐标失效。

**容易混淆**　只调整观察平面。若要求输出斜向重采样体，明确参考网格、插值和边界。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[点、线、曲线、平面与 ROI](Markups.md) · [切片叠加与三维视图](ViewControllers.md) · [按参考体重采样](ResampleScalarVectorDWIVolume.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/reformat.html) · [返回手册](../../PROTOCOL.md)
