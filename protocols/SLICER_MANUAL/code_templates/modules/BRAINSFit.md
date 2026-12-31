# 按图像内容自动配准 · General Registration (BRAINS)

> 以固定体为参考，对移动体估计配准变换，必要时生成对齐体。

<!-- match: 自动配准 刚体配准 仿射配准 图像配准 CT和MR 融合 错位 registration BRAINS -->

**输入与结果**　固定体、移动体、可选初始化与掩膜 → 变换及可选的重采样图像。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `BRAINSFit`。常用字段有 `fixedVolume`、`movingVolume`、`initializeTransformMode`、`initialTransform`、`useRigid`、`useAffine`、`linearTransform`、`outputVolume`、`interpolationMode`。按当前检查结果区分输入、参数和输出。

**面板操作**　打开 General Registration (BRAINS)。固定参考，明确移动对象及准许的自由度，设置初始化和独立输出。执行完再看叠加与棋盘。

**结果检查**　检查执行状态、变换方向、覆盖范围和多处对应位置。检查输出体网格与固定体的关系。

**容易混淆**　只在已授权的配准模型范围内调整。局部良好不代表整体对齐。已重采样的图像不能再套一遍同一变换。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[检查和应用空间变换](Transforms.md) · [棋盘格对齐检查](CheckerBoardFilter.md) · [应用已有配准结果](BRAINSResample.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/brainsfit.html) · [返回手册](../../PROTOCOL.md)
