# 查看与整理表格 · Tables

> 浏览统计、逐点采样和其他模块产生的表格，核对行列与单位。

<!-- match: 表格 查看结果 列名 统计表 表格导出 csv 数据表 table -->

**输入与结果**　Table 节点、行列选择和元数据 → 可用于分析或绘图的结构化数据。

**先查接口**　读取 `vtkMRMLTableNode.GetTable()` 中的列、行数与类型。需要修改或派生列时使用独立副本。

**面板操作**　在 Tables 中选表，核对分段、时间或对象标识与列说明。指定另存文件时再按授权导出。

**结果检查**　确认行数、空值、数值类型、单位和小数精度。先按稳定标识对齐两张表，再进行比较。

**容易混淆**　行号随排序变化。重复列名和仅凭颜色识别都可能造成匹配错误。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[统计分割指标](SegmentStatistics.md) · [绘制线图与柱状图](Plots.md) · [沿线采样灰度](LineProfile.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/tables.html) · [返回手册](../../PROTOCOL.md)
