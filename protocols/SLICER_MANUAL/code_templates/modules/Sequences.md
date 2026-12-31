# 浏览动态数据和多帧 · Sequences

> 按时间或索引播放一组节点并联动其他序列。

<!-- match: 时间序列 动态影像 多帧 4D cine 序列浏览器 同步播放 sequence browser -->

**输入与结果**　序列、序列浏览器和相应代理节点 → 可选择的帧和同步显示。

**先查接口**　读取 `vtkMRMLSequenceNode` 的索引名、单位和索引值。通过 `vtkMRMLSequenceBrowserNode` 切换项目，再查代理节点。

**面板操作**　选择主序列和同步序列，先关闭录制。暂停在目标帧，确认浏览器指向正确代理后再测量。

**结果检查**　检查帧数、首末时间、同步关系和所选索引。抽查切换前后的代理体和标记。

**容易混淆**　代理节点会随帧刷新。需要固定单帧时复制数据，确认保存变化及录制开关，避免写回其他帧。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[导出视图图像和序列](ScreenCapture.md) · [切片叠加与三维视图](ViewControllers.md) · [绘制线图与柱状图](Plots.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/sequences.html) · [返回手册](../../PROTOCOL.md)
