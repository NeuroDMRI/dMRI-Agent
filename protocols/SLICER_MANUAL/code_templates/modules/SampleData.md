# 加载公开样例 · Sample Data

> 从 Welcome 获取公开测试数据，用已知输入复现流程。

<!-- match: 欢迎页 欢迎界面 示例数据 样本 测试数据 样例 下载 CT-MR Brain MRHead CTChest sample data -->

**输入与结果**　已登记的样例名 → 一个或多个新场景节点，部分资源可能只下载文件。

**先查接口**　先查 SampleDataLogic 的本地登记表。已核对名称时可用 `SampleData.downloadSample`。多节点样例逐项核对，不按第一个返回值猜模态。

**面板操作**　Welcome → Download Sample Data。选择样例，等下载和加载完毕，回 Data 查新节点，确认目标背景体。

**结果检查**　检查来源、体素范围、尺寸和模态。重跑前辨别同名旧节点与本次返回项。

**容易混淆**　首次下载可能联网。内置 CT-MR Brain 包含多种图像，选 CT 时确认前景叠加。ICH-ADAPT2 来自额外样例来源，不列作出厂数据。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[检查场景与数据层级](Data.md) · [检查源体和窗宽窗位](Volumes.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/sampledata.html) · [返回手册](../../PROTOCOL.md)
