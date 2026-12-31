# 校正 MRI 强度不均 · N4ITK MRI Bias correction

> 估计缓慢变化的偏置场，减少同一组织的低频强度漂移。

<!-- match: 偏场 偏置场 场不均 强度不均 匀场 N4ITK MRI bias correction -->

**输入与结果**　合适的 MR 标量体、可选同网格前景掩膜 → 校正体和可选偏置场。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `N4ITKBiasFieldCorrection`。常用字段有 `inputImageName`、`maskImageName`、`outputImageName`、`outputBiasFieldName`、`numberOfIterations`、`shrinkFactor`、`splineDistance`。按当前检查结果区分输入、参数和输出。

**面板操作**　检查信号和掩膜范围。选择独立输出，依据任务设置降采样和迭代参数。必要时保留估计场便于检查。

**结果检查**　比较校正前后同一区域的剖面，检查估计场是否平缓，核对几何、非有限值和掩膜边界。

**容易混淆**　偏置校正不能替代配准、去噪或 CT 强度标定。不要默认改变需保留绝对强度的数据。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[沿线采样灰度](LineProfile.md) · [多体并排比较](CompareVolumes.md) · [按标签遮罩标量体](MaskScalarVolume.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/n4itkbiasfieldcorrection.html) · [返回手册](../../PROTOCOL.md)
