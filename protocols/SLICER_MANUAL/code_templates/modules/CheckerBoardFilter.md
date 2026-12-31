# 棋盘格对齐检查 · CheckerBoard Filter

> 交错显示两幅同网格图像，观察结构在格子边界能否衔接。

<!-- match: 棋盘 棋盘格 棋盘图 检查配准 接缝 校验对齐 检查对齐 配准检查 配准后 checkerboard -->

**输入与结果**　同网格两幅体图像和分块数量 → 新的交错体图像。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `CheckerBoardFilter`。常用字段有 `inputVolume1`、`inputVolume2`、`checkerPattern`、`outputVolume`。按当前检查结果区分输入、参数和输出。

**面板操作**　选定参考体和已对齐的结果，调三轴分块数，生成新输出。切到多层检查界面两侧的结构。

**结果检查**　核对两源的完整几何和多处接缝。换分块尺度复查，并与半透明叠加对照。

**容易混淆**　本操作只作比较，网格不一致须先处理。强度反差大时不能靠接缝颜色判断配准质量。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[多体并排比较](CompareVolumes.md) · [按图像内容自动配准](BRAINSFit.md) · [切片叠加与三维视图](ViewControllers.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/checkerboardfilter.html) · [返回手册](../../PROTOCOL.md)
