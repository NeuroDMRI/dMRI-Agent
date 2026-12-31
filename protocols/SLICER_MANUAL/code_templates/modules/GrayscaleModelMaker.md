# 从连续灰度取等值面 · Grayscale Model Maker

> 给定一个强度等值直接生成三角网格。

<!-- match: 等值面 灰度转模型 isosurface marching cubes 灰度建模 -->

**输入与结果**　连续灰度体、等值与可选平滑减面设置 → 新几何模型。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `GrayscaleModelMaker`。常用字段有 `InputVolume`、`OutputGeometry`、`Threshold`、`Smooth`、`Decimate`。按当前检查结果区分输入、参数和输出。

**面板操作**　核实原始强度范围，在区间内选择等值。先看未过度平滑的网格，再按需调整。

**结果检查**　检查表面是否存在、边界开放处和连通部分，在切片交线上核对位置。

**容易混淆**　单一等值面不能替代经编辑的多目标分割。若数据为离散标签图，查 Model Maker。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[从离散标签生成模型](ModelMaker.md) · [编辑分割](SegmentEditor.md) · [查看与管理表面模型](Models.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/grayscalemodelmaker.html) · [返回手册](../../PROTOCOL.md)
