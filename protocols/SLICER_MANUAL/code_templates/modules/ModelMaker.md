# 从离散标签生成模型 · Model Maker

> 为选定标签或多个标签建立表面网格。

<!-- match: 标签转模型 标签图生成模型 label to model 多标签网格 批量建模 -->

**输入与结果**　离散标签体、可选颜色表和标签集合 → 一个或多个表面模型。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `ModelMaker`。常用字段有 `InputVolume`、`ColorTable`、`GenerateAll`、`Labels`、`StartLabel`、`EndLabel`、`JointSmoothing`、`Smooth`、`Decimate`、`ModelSceneFile`。按当前检查结果区分输入、参数和输出。

**面板操作**　明确标签集合或范围，按当版输出接口建立模型，复核是否需要联合平滑。涉及文件输出需确认保存目标。

**结果检查**　核对非空标签与模型的对应关系、名称颜色、接触边界和变换。

**容易混淆**　若已有 Segmentation，直接从 Segmentations 导出所需段通常更简单。重叠分段不能靠单标签值完整描述。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[管理分割与格式转换](Segmentations.md) · [从连续灰度取等值面](GrayscaleModelMaker.md) · [查看与管理表面模型](Models.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/modelmaker.html) · [返回手册](../../PROTOCOL.md)
