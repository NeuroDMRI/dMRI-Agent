# 处理网格质量 · Surface Toolbox

> 清理表面、减少三角形、调整法线、平滑或填补有限孔洞。

<!-- match: 网格简化 减面 平滑网格 平滑模型 表面平滑 填洞 修补网格 网格碎块 法线 三角面太多 decimation mesh smoothing -->

**输入与结果**　输入模型和所选滤镜 → 新的输出模型。

**先查接口**　核实 `SurfaceToolboxLogic` 的 `clean`、`decimate`、`smooth`、`fillHoles`、`computeNormals` 等方法。逐项作用于副本。

**面板操作**　选择输入和独立输出，只启用所需滤镜。分步查看效果，需额外依赖的功能先确认环境，勿自动安装。

**结果检查**　比较处理前后的顶点与单元数、开放边、连通部分和表面偏差。对关键孔道和薄壁做局部检查。

**容易混淆**　填洞可能封住真实开口，减面与平滑会改变轮廓。若只需改善分割的显示，先查闭合表面转换参数。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[查看与管理表面模型](Models.md) · [管理分割与格式转换](Segmentations.md) · [按平面或曲线切网格](DynamicModeler.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/surfacetoolbox.html) · [返回手册](../../PROTOCOL.md)
