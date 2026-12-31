# 高斯平滑体数据 · Gaussian Blur Image Filter

> 按物理尺度平滑连续灰度体，抑制高频变化。

<!-- match: 高斯滤波 高斯模糊 平滑灰度图 平滑体数据 gaussian denoise -->

**输入与结果**　连续灰度体和标准差 → 平滑后的新体。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `GaussianBlurImageFilter`。常用字段有 `inputVolume`、`outputVolume`、`sigma`。按当前检查结果区分输入、参数和输出。

**面板操作**　选独立输出，按图像物理单位设置 Sigma。与原图在相同窗宽窗位下对照。

**结果检查**　检查几何、强度范围及细小结构的边缘变化，记录 sigma 及单位。

**容易混淆**　会改变源强度的分布。已有阈值不能直接迁移到滤波后数据。离散标签不应用普通高斯灰度滤波。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[中值滤波](MedianImageFilter.md) · [多体并排比较](CompareVolumes.md) · [编辑分割](SegmentEditor.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/gaussianblurimagefilter.html) · [返回手册](../../PROTOCOL.md)
