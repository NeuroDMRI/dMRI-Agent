# 统计分割指标 · Segment Statistics

> 按分段测量体素数、掩膜体积、表面积与源体强度分布。

<!-- match: 统计体积 计算体积 毫升 mL 体素数 面积 直方图 均值 中位数 灰度统计 分割体积 体积不一致 volume statistics -->

**输入与结果**　分割、可选标量参考体与插件选择 → 按分段汇总的测量记录和可选 Table。

**先查接口**　用 `SegmentStatistics.SegmentStatisticsLogic` 设置独立参数节点，指定 Segmentation、ScalarVolume、visibleSegmentsOnly 和插件，依次 `computeStatistics()`、`getStatistics()`。

**面板操作**　选择分割与参考体，按需启用 Labelmap、Scalar volume 或 Closed surface。决定是否仅统计可见分段，再 Apply。

**结果检查**　按分段 ID 核对行。正交均匀无缩放网格下，掩膜体积 mL 等于体素数乘三轴间距乘积再除以 1000。记录列来源和单位。

**容易混淆**　表面体积与体素体积方法不同。Scalar volume 只覆盖参考体覆盖的部分。遮挡、重采样及重叠分段可能改变解释，避免直接相加。

**受限图形模式**　仅可统计本会话创建的 CT 草稿。

**关联模块**　[查看与整理表格](Tables.md) · [管理分割与格式转换](Segmentations.md) · [检查源体和窗宽窗位](Volumes.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/segmentstatistics.html) · [返回手册](../../PROTOCOL.md)
