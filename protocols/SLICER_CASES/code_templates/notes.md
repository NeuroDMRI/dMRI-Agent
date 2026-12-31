# 版本差异、图号与操作勘误

[案例索引](../PROTOCOL.md) · [来源记录](source-map.json)

以原书标题和正文块顺序定位。正文块从 0 计数，只计文档主体直属段落和表格。每个小节保留原编号，空白段、图标和重复截图没有拆成操作。入选插图按原始文件逐字节保留。对照时采用媒体文件、图题所在块和图号三者，不能只看图号。

| 位置 | 原文或图示差异 | 案例中的处理 |
| --- | --- | --- |
| 1.1、1.3 | Windows 快捷键、早期版本和菜单引用并存，关闭场景回指路径设置图 | 以控件文字和作用为准。关闭提示取图 1-3-24 |
| 2.2、2.3 | CT 输入描述与 MR 示例不一致，皮质章节前置引用错位 | 核对模态与图谱。2.3 复用 2.2 验证后的灰度体 |
| 2.4 | 文字回指 2-2-31、2-2-32，图题实际为 2-4-31、2-4-32 | 依据右键菜单，执行标签图转分割。保存格式按实际节点选择 |
| 2.5、2.6 | 跨节步骤编号与当前节次不符，部分工具栏来自旧版 | 统一按源体、阈值、修整、导出对象串联，按工具名查找 |
| 3.1 | 图 3-1-8 为 FSLToNrrd | 与 DICOM 导入及已有节点另存分开 |
| 3.3 至 3.7 | 原书回指 3.2.1、3.2.2、3.2.3 等旧节次，多处图号交叉 | 按掩膜 3.2、张量 3.3、图符 3.4、FA 3.5、追踪 3.6 接续 |
| 3.4、3.7 | 图符面板按 FA 着色，正文另用方向着色。ROI 图中前景为 FA 30%，正文为 DTI 40% | 分别描述显示方式，操作时检查实际 B、F 和 L |
| 3.6 | 提及图 3-6-7 的句子也以图号开头 | 将带设置面板的实际图题块 1405 与图片块 1404 配对 |
| 4.1、4.3 | 保存示例中混有 T1、DTI_finish 等名称，4-3-7 至 4-3-9 重号 | 以本次固定体、移动体和输出 ID 为准。4-3-9 选择最后的 Data 图，图题块 1650 |
| 4.4 | OM 和 AC–PC 目标混用，示意长线不能确认联合点，重采样图仍显示 Transform Node 为 None | 单独核实基准和点位。明确选择已计算的变换，核对输出。保存步骤对应图 4-4-33 |

## 对照资料

- 导入及保存参照 [Slicer 数据加载与保存](https://slicer.readthedocs.io/en/latest/user_guide/data_loading_and_saving.html)。
- 编辑、表示和统计分开核对 [Segment Editor](https://slicer.readthedocs.io/en/latest/user_guide/modules/segmenteditor.html)、[Segmentations](https://slicer.readthedocs.io/en/latest/user_guide/modules/segmentations.html) 与 [Segment Statistics](https://slicer.readthedocs.io/en/latest/user_guide/modules/segmentstatistics.html)。
- 扩散数据按 [DWIConvert](https://slicer.readthedocs.io/en/latest/user_guide/modules/dwiconvert.html) 的实际转换模式及 [SlicerDMRI](https://dmri.slicer.org/) 的模块能力核对。
- 空间操作核对 [Transforms](https://slicer.readthedocs.io/en/latest/user_guide/modules/transforms.html)、[BRAINS](https://slicer.readthedocs.io/en/latest/user_guide/modules/brainsfit.html)、[Landmark Registration](https://slicer.readthedocs.io/en/latest/user_guide/modules/landmarkregistration.html) 和 [Resample Scalar/Vector/DWI Volume](https://slicer.readthedocs.io/en/latest/user_guide/modules/resamplescalarvectordwivolume.html)。

这些资料用于核对语义。书中包含 5.6.2 和更早版本的界面。检索工具只读教材，不能证明扩展已经安装、参数完全兼容或算法已在当前患者上运行。
