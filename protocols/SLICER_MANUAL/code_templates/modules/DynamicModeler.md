# 按平面或曲线切网格 · Dynamic Modeler

> 在模型表面进行平面切割、曲线裁切或边界提取，支持输入变化后重新计算。

<!-- match: 网格切割 平面切模型 切模型 裁剪网格 裁剪模型 曲线裁切 切开模型 弯曲边界 plane cut curve cut -->

**输入与结果**　模型和标记平面或曲线 → 一个或多个新模型。

**先查接口**　创建 `vtkMRMLDynamicModelerNode`，按所选工具核对输入输出引用角色及参数，先单次运行再考虑连续更新。

**面板操作**　选 Plane cut 或 Curve cut，绑定输入、平面或曲线和独立输出。明确保留哪侧，按需求选择封口。

**结果检查**　检查法向与正负侧，比较补集、边界、闭合性和保留范围。完成后检查自动更新状态。

**容易混淆**　模型切割不会同步修改源分割。若目标是体素层面的自由剪切，查 Segment Editor 的 Scissors。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[点、线、曲线、平面与 ROI](Markups.md) · [查看与管理表面模型](Models.md) · [编辑分割](SegmentEditor.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/dynamicmodeler.html) · [返回手册](../../PROTOCOL.md)
