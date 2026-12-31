# 用对应点拟合变换 · Fiducial Registration

> 利用已有的两组对应点计算刚体、相似或仿射变换。

<!-- match: 地标点配准 已有点列 刚体点配准 点对点 拟合 对应点 RMS fiducial registration -->

**输入与结果**　一一有序匹配的 Fixed、Moving 点列 → 变换和拟合误差。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `FiducialRegistration`。常用字段有 `fixedLandmarks`、`movingLandmarks`、`transformType`、`saveTransform`、`rms`、`outputMessage`。按当前检查结果区分输入、参数和输出。

**面板操作**　选取两组点列，明确模型类型，创建新变换后 Apply。把变换挂到移动对象上预览，检查方向。

**结果检查**　按点位逐个验证输入顺序和世界坐标，读取 RMS 与输出消息，并使用独立位置检查。

**容易混淆**　顺序错误时即使拟合完成也可能整体错误。刚体至少需三个非共线点，三维仿射至少需四个非共面点，数据退化时停止。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[交互式标点配准](LandmarkRegistration.md) · [点、线、曲线、平面与 ROI](Markups.md) · [检查和应用空间变换](Transforms.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/fiducialregistration.html) · [返回手册](../../PROTOCOL.md)
