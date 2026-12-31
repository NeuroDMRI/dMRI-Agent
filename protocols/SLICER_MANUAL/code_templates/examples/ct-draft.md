# 从 CT 重建颅骨和血肿候选

[返回主索引](../../PROTOCOL.md) · [更多示例](INDEX.md)

这个例子展示案例如何引用同一份模块手册，以及何时把控制交还给模型。仅描述现有双目标 CT 工具，示例中的链接不会触发任何动作。

## 先确定输入与输出

- 输入为已选中的头颅 CT。核实当前背景体、强度、几何和源数据。公开测试可使用 [Sample Data](../modules/SampleData.md) 中 CT-MR Brain 的 CT。这个样例可以测试没有明确候选时的分支。不要预设每个样例都有血肿。
- 输出为独立的颅骨草稿、具备条件时的疑似区域草稿、测量结果与复核提示。保留原数据与已有分割。仅要求展示骨结构时，也可以查 [Volume Rendering](../modules/VolumeRendering.md)。

## 哪些步骤可以合在一起

| 决策点 | 一次操作中本地完成的事 | 再次判断所需证据 |
| --- | --- | --- |
| 识别源体 | [Volumes](../modules/Volumes.md) 检查输入、切换窗位并定位待复核区域 | 源体状态、候选状态和当前切面 |
| 生成颅骨 | [Segment Editor](../modules/SegmentEditor.md) 创建专属段、绑定源体、阈值、核对掩膜、空间筛选、连通区处理并创建表面 | 体素数、实际覆盖范围与叠加 |
| 处理候选 | 仅在 Volumes 返回 `needs_review` 且用户要求时，单独生成 `hematoma_candidate` | 多层位置、误入和漏选情况。没有可靠结果时停止该分支 |
| 测量与呈现 | [Segment Statistics](../modules/SegmentStatistics.md) 读取已生成分段，返回名称和掩膜体积 | 检查单位与实际草稿数量，再检查三维视图并说明限制 |

受限模式下第二行对应一次 `slicer_module(frame=当前帧, module="SegmentEditor", target="skull")`。程序在本地依次操作和验证，无需模型为每个按钮推理。各行之间仍按工具契约重新观察。手册不提供可执行脚本或跨帧重放。

## 案例没有覆盖的情况

- 用户说“保留我点中的这块”。查 `slicer_manual(module="SegmentEditor", section="Islands")`。点选保留和最大块保留可能产生不同结果。双目标 CT 工具不能直接改用单草稿点选操作。
- 如果两块相连，先检查是否存在需要处理的连接。可查 Grow from seeds、Erase 或 Scissors。缺少边界信息或当前权限没有对应操作时，指出需人工处理的位置。
- 看不懂按钮时再看[图标](../figures/tools.png)、[阈值](../figures/threshold.png)、[连通区](../figures/islands.png)或[剪刀](../figures/scissors.png)。这些图来自合成数据，不能用于定位患者图像。

## 复核

记录实际生成的节点、体素数、体积与未解决问题。没有明确候选不代表排除出血。不要把草稿当作临床结论。

[模块选择与执行](../topics/modules.md) · [验证与证据](../topics/composition.md)
