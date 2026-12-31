# 应用已有配准结果 · Resample Image (BRAINS)

> 将已知变换作用到其他图像，输出到选定参考空间。

<!-- match: 应用变换 配准后重采样 重用变换 标签传播 warp resample image brains -->

**输入与结果**　待变换体、参考体、已知变换 → 新的重采样图像。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `BRAINSResample`。常用字段有 `inputVolume`、`referenceVolume`、`warpTransform`、`interpolationMode`、`inverseTransform`、`pixelType`、`defaultValue`、`outputVolume`。按当前检查结果区分输入、参数和输出。

**面板操作**　在 Resample Image (BRAINS) 中选择输入、参考及变换，核实方向，指定插值和越界填充值。标签优先最近邻。

**结果检查**　检查输出网格与参考体一致，已知标志点是否落到预期位置，边缘是否缺损。

**容易混淆**　重新估计变换应查 BRAINSFit。若移动体已挂父变换，须先明确当前坐标系，避免再次应用。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[按图像内容自动配准](BRAINSFit.md) · [检查和应用空间变换](Transforms.md) · [棋盘格对齐检查](CheckerBoardFilter.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/brainsresample.html) · [返回手册](../../PROTOCOL.md)
