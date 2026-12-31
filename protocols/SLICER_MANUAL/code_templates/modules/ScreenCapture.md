# 导出视图图像和序列 · Screen Capture

> 按指定布局和相机采集切片序列、旋转视图或拼图。

<!-- match: 截图 导出图片 截屏 转一圈 视频 拼图 灯箱 动画 screen capture lightbox -->

**输入与结果**　可见视图、采集范围、输出设置 → 用户授权位置的图片、序列或视频。

**先查接口**　已明确视图与输出时查 `ScreenCaptureLogic.captureImageFromView` 或所需序列方法。只检查当前画面时优先使用临时观察。

**面板操作**　选择目标视图、模式、范围和帧数。预览两端，核对标注，确认输出目录与文件名后 Capture。

**结果检查**　检查帧数、分辨率、旋转或切片方向、文字和身份信息及场景恢复情况。视频编码器需另行确认。

**容易混淆**　长期文件导出与临时观察分开授权。画面可能含文字、面部或其他叠加，不随手册查询自动采集。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[浏览动态数据和多帧](Sequences.md) · [沿曲线移动三维相机](Endoscopy.md) · [切片叠加与三维视图](ViewControllers.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/screencapture.html) · [返回手册](../../PROTOCOL.md)
