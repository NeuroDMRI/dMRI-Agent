# 从扩散序列到标量图或流线

[案例索引](../../PROTOCOL.md)

**输入**　可以从 DICOM、带梯度的 DWI、现成 DTI、FA 或已有 ROI 开始。先判定节点内容和处理来源，再决定缺哪一步。

| 现状与目标 | 下一步 | 通过条件 |
| --- | --- | --- |
| 只有原始 DICOM 或 FSL 文件 | [3.1 导入与转换](../cases/3.1.md) | DWI 分量与 b 值、梯度对应 |
| 有 DWI，缺掩膜 | [3.2 基线与掩膜](../cases/3.2.md) | 掩膜与处理后的 DWI 对齐，覆盖合理 |
| 有 DWI 和掩膜，缺张量 | [3.3 拟合](../cases/3.3.md) | DTI 节点含有效张量，记录 LS 或 WLS |
| 只看主方向 | [3.4 图符](../cases/3.4.md) | 显示方式、颜色映射和切片可见性正确 |
| 需要独立 FA 或 MD | [3.5 标量](../cases/3.5.md) | 实际标量节点、几何和单位可核对 |
| 全脑播种 | [3.6 全脑流线](../cases/3.6.md) | DTI 加脑掩膜，种子标签存在 |
| 胼胝体播种 | [3.7 局部播种](../cases/3.7.md) | DTI 加经 FA 辅助绘制并核验的 ROI 标签 |
| 只剩 FA，要求追踪 | 暂停 | 需要恢复方向模型，不能从 FA 单独确定方向 |

**执行**　优先核实本机扩散组件。确认来源、方法和输出路径后，转换、参数回读、拟合及标量计算可以按依赖顺序由已有接口执行。遇到不同采集、运动校正后参考变化、掩膜复核或 ROI 定位时先停。教材没有给出完整的畸变与运动校正方案，不得把未做的预处理记为完成。

**场景执行要点（Slicer 5.12.3、SlicerDMRI）**　任务指向当前 Slicer 已载入的 DWI、DTI、基线或标签图时，先列场景节点，按 MRML 类型与网格匹配确认输入并使用实际节点 ID。对未导入的原始数据才查用户给定的文件目录。以下是本机实测的模块标识与关键字段，提交前查询安装的实际 schema：

| 案例 | 实测模块标识与操作 |
| --- | --- |
| 3.2 | `DiffusionWeightedVolumeMasking`，`inputVolume`、`outputBaseline`、`thresholdMask`，按 b 值选择 `baselineBValueThreshold`，回读标签前景。 |
| 3.3 | `DWIToDTIEstimation`，`inputVolume`、`inputMaskVolume`、`outputTensor`、`outputBaseline`，书例 `estimationMethod=WLS`、`ShiftNegativeEigenvalues=True`。 |
| 3.4 | Volumes 绑定目标 DTI，确认图符显示节点的 `SetVisibility2D`，重绘切片并确认 `GetSliceOutputPolyData()` 非空。 |
| 3.5 | `DiffusionTensorScalarMeasurements`（界面标题 Diffusion Tensor Scalar Maps），分别运行 `operation=FractionalAnisotropy` 或 `MeanDiffusivity`。读数使用实际 IJK-to-RAS 矩阵，将 NumPy KJI 转为 IJK。 |
| 3.6–3.7 | `TractographyLabelMapSeeding`（界面标题 Tractography ROI Seeding），`InputVolume`、`InputROI`、`OutputFibers`、`ROIlabel`，实际流线数量与空间关系需回读。 |

具体调用用 `slicer_manual(module="diffusion", section="DWIToDTIEstimation")` 或按目标换用同名 CLI。切片图符直接看 `slicer_manual(module="Volumes", section="Tensor glyphs")`，追踪看 `slicer_manual(module="tractography", section="TractographyLabelMapSeeding")`。ROI 来自未经解剖标注的计算代理时，应记录其来源并只验证处理机制。

**输出**　仅交付请求的结果，保留源体引用、梯度、参数、空间和质控说明。全脑播种与胼胝体播种可以分别从张量开始，不要求先生成全脑束。
