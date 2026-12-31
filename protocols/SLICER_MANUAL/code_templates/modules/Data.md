# 检查场景与数据层级 · Data

> 定位已有体、分割、模型、标注和变换关系，识别同名对象。

<!-- match: 场景树 数据树 subject hierarchy 节点 列表 层级 同名 隐藏 眼睛 图层 转换标签图 找不到数据 -->

**输入与结果**　当前场景 → 对象类型、节点 ID、父层级、显示状态和变换关系。

**先查接口**　用 `mcp_slicer_list_nodes`（若可用）或 MRML 按类查找。用 `vtkMRMLSubjectHierarchyNode` 读取层级，另查 `GetParentTransformNode()`。

**面板操作**　在 Subject hierarchy 展开目标项。眼睛控制可见性，右键按对象类型提供转换等功能。检查 Transform 列和切片背景。

**结果检查**　以当前会话的 ID、节点类、引用关系复核。确认目标确实在预期视图中，保留其他对象。

**容易混淆**　树中同一文件夹不代表空间对齐。名称会重复，场景重开后 ID 可变。删除、硬化、覆盖原图前需另行确认。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[检查源体和窗宽窗位](Volumes.md) · [管理分割与格式转换](Segmentations.md) · [检查和应用空间变换](Transforms.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/data.html) · [返回手册](../../PROTOCOL.md)
