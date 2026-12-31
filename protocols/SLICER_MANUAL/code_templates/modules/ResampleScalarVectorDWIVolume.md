# 按参考体重采样 · Resample Scalar/Vector/DWI Volume

> 把标量、向量或 DWI 放入指定的参考网格，可组合已知变换。

<!-- match: 重采样到参考 参考网格 标签图对齐 最近邻 统一网格 方向不同 配准后标签 resample to reference -->

**输入与结果**　输入体、参考体或明确网格、可选变换 → 新体数据。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `ResampleScalarVectorDWIVolume`。常用字段有 `inputVolume`、`referenceVolume`、`outputVolume`、`transformationFile`、`interpolationType`、`inverseITKTransformation`、`defaultPixelValue`。按当前检查结果区分输入、参数和输出。

**面板操作**　确认源体与参考体，选择已知变换。若两者已在同一物理空间只需换网格，可用恒等变换。标签或离散掩膜选 nn，连续图像按协议选插值。

**结果检查**　逐项比对尺寸、spacing、origin、方向和变换。离散标签输出不应出现原标签集合和背景以外的值。

**容易混淆**　同尺寸并不保证同网格。DWI 要保留梯度信息并按模块要求使用合适的表示。张量体另选专用重采样方法。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[检查和应用空间变换](Transforms.md) · [只调整标量体间距](ResampleScalarVolume.md) · [应用已有配准结果](BRAINSResample.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/resamplescalarvectordwivolume.html) · [返回手册](../../PROTOCOL.md)
