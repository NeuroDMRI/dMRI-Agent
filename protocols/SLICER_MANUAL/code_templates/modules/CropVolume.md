# 裁剪与调整采样网格 · Crop Volume

> 根据空间 ROI 生成局部体，可选等距采样和插值。

<!-- match: 裁剪 截取局部 ROI裁剪 剪裁 缩小计算范围 各向同性 等距体素 isotropic crop volume -->

**输入与结果**　源体和 Markups ROI → 具有独立参考几何的新体。

**先查接口**　在 `vtkMRMLCropVolumeParametersNode` 中设置输入、ROI、输出和采样方式，调用 `slicer.modules.cropvolume.logic().Apply`。标签使用最近邻。

**面板操作**　选择 Input volume、ROI 和新输出。对照三切面确认覆盖范围。沿原网格截取可选 Voxel-based，需要新方向或间距时选插值模式。

**结果检查**　验证输出 spacing、方向、起点、尺寸与世界坐标边界。确认目标及所需上下文均保留。

**容易混淆**　只为显示去遮挡时选体绘制 ROI。减小间距会增加体素数，不能补回采集中缺失的细节。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[点、线、曲线、平面与 ROI](Markups.md) · [体绘制](VolumeRendering.md) · [按参考体重采样](ResampleScalarVectorDWIVolume.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/cropvolume.html) · [返回手册](../../PROTOCOL.md)
