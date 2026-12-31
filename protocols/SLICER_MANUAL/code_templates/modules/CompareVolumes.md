# 多体并排比较 · Compare Volumes

> 把多份体数据并排显示，联动浏览原图和处理结果。

<!-- match: 并排查看 并排比较 同步对比 对照 比较体数据 多窗口 联动 切换前后 side by side -->

**输入与结果**　两份以上体数据、布局和方向 → 分配到各视窗的显示结果。

**先查接口**　通过 `CompareVolumesLogic` 核实可用布局接口，或用布局管理器与切片合成节点按目标视图分配体，先记下原布局。

**面板操作**　选要比较的体与切面方向，生成布局，联动移动至同一位置。比较原始灰度时留意各自的显示窗口。

**结果检查**　核对每个视图对应的节点、世界位置、方向及父变换。

**容易混淆**　并排后仍可能错位。若空间未对齐，先查变换链。输出差图或交错棋盘属于额外操作。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[切片叠加与三维视图](ViewControllers.md) · [检查和应用空间变换](Transforms.md) · [棋盘格对齐检查](CheckerBoardFilter.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/comparevolumes.html) · [返回手册](../../PROTOCOL.md)
