# 绘制线图与柱状图 · Plots

> 把表格中的数值列映射为一条或多条可交互系列。

<!-- match: 画图 折线图 柱状图 散点图 曲线图 绘图 趋势 chart -->

**输入与结果**　有效数值表、X 与 Y 列 → PlotSeries、PlotChart 和可见绘图视图。

**先查接口**　用 `vtkMRMLPlotSeriesNode` 绑定数据表与列，加入 `vtkMRMLPlotChartNode`，在包含 Plot 的布局中显示。

**面板操作**　选择表、系列和图表类型。检查横轴来自实际数值列还是行号，注明单位并区分各系列。

**结果检查**　比对原表中的首尾值、峰值和缺失值，确认系列与图例对应。

**容易混淆**　采样间隔不均匀时行号会扭曲时间或距离。绘制多序列前先核实单位。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[查看与整理表格](Tables.md) · [沿线采样灰度](LineProfile.md) · [浏览动态数据和多帧](Sequences.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/plots.html) · [返回手册](../../PROTOCOL.md)
