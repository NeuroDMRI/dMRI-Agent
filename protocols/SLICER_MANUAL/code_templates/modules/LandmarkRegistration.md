# 交互式标点配准 · Landmark Registration

> 在固定体与移动体上逐对标出对应点，交互检查配准。

<!-- match: 标点配准 手动配准 成对标记 配准微调 配准点 调整配对 landmark registration -->

**输入与结果**　固定体、移动体及匹配的点集 → 由所选方法估计的空间变换和预览。

**先查接口**　用 `LandmarkRegistrationLogic.landmarksForVolumes` 检查关联点表。已有明确点序且只需拟合时，可查 FiducialRegistration 的参数。

**面板操作**　选 Fixed 和 Moving，添加一对标志点，在各视窗分别校对后继续。按任务约束选择方法，查看变换结果。

**结果检查**　核对各对标签、空间分布和几何是否足以约束所选模型。保留部分独立位置检查结果。

**容易混淆**　点少、共线、配错侧或集中在很小区域时要暂停。变换预览与重采样输出是不同交付物。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[点、线、曲线、平面与 ROI](Markups.md) · [用对应点拟合变换](FiducialRegistration.md) · [检查和应用空间变换](Transforms.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/landmarkregistration.html) · [返回手册](../../PROTOCOL.md)
