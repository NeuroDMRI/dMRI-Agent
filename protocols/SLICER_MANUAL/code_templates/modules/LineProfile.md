# 沿线采样灰度 · Line Profile

> 沿直线或曲线测量强度随距离的变化，辅助判断分界。

<!-- match: 强度曲线 灰度曲线 灰度剖面 灰度沿线 沿线取样 剖面 峰宽 峰值 line profile -->

**输入与结果**　源体和至少两个已定义控制点的线或曲线 → 距离与强度表、可选峰值表和曲线图。

**先查接口**　配置 `LineProfileLogic.getParameterNode()` 的 inputVolume、inputLine 和输出表，核对采样设置后 `update()`。

**面板操作**　Markups 放置穿过关注边界的线，在 Line Profile 选择体和线，指定输出表和采样分辨率。需要动态观察时再启用自动更新。

**结果检查**　核对起止位置、方向、距离单位和采样值，确认整条线位于源体覆盖范围。

**容易混淆**　曲线上的峰值依赖采样位置与插值。局部样本不能单独决定全卷阈值。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[点、线、曲线、平面与 ROI](Markups.md) · [查看与整理表格](Tables.md) · [绘制线图与柱状图](Plots.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/lineprofile.html) · [返回手册](../../PROTOCOL.md)
