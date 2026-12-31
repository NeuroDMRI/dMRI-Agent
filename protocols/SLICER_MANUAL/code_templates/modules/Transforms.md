# 检查和应用空间变换 · Transforms

> 查看父子关系，预览平移、旋转和形变，核对正反方向。

<!-- match: 变换矩阵 平移 旋转 移动 硬化 固化 harden 变换方向 逆矩阵 父变换 空间错位 对不齐 -->

**输入与结果**　移动节点、变换、目标坐标系 → 可撤去的父变换关联，或经确认写入数据的变换。

**先查接口**　先读 `GetParentTransformNode()` 与变换链，在线性情形检查矩阵。确认方向后用 `SetAndObserveTransformNodeID` 挂接并仅对副本考虑 Harden。

**面板操作**　在 Transforms 中选择变换和要移动的对象，移动到已变换列表后回看多处对应结构。记录原父节点以便恢复。

**结果检查**　用已知点检验变换方向，并检查子节点、世界坐标和几何。保留变换前数据。

**容易混淆**　硬化会把变化写进对象，非线性变换还可能触发重采样。重复挂接与重复重采样会造成二次位移。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[按图像内容自动配准](BRAINSFit.md) · [按参考体重采样](ResampleScalarVectorDWIVolume.md) · [多体并排比较](CompareVolumes.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/transforms.html) · [返回手册](../../PROTOCOL.md)
