# 只调整标量体间距 · Resample Scalar Volume

> 保持同一物理空间，按指定三轴间距重新采样。

<!-- match: 改间距 调整间距 标量重采样 分辨率 spacing 各向同性体素 -->

**输入与结果**　标量体和目标间距 → 新标量体。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `ResampleScalarVolume`。常用字段有 `InputVolume`、`OutputVolume`、`outputPixelSpacing`、`interpolationType`。按当前检查结果区分输入、参数和输出。

**面板操作**　选择输入与新输出，填写三轴间距。各轴为 0 时沿用该轴原值。离散标签用最近邻，连续图像依据任务选插值。

**结果检查**　核对新间距、覆盖范围、方向、强度与输出体素数，检查边界舍入。

**容易混淆**　本模块使用恒等变换，仅改变 spacing 无法对齐任意参考体的原点和方向。插值加密不能重建未采集细节。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[按参考体重采样](ResampleScalarVectorDWIVolume.md) · [裁剪与调整采样网格](CropVolume.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/resamplescalarvolume.html) · [返回手册](../../PROTOCOL.md)
