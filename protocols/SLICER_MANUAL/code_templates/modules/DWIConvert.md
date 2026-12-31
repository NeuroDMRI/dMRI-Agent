# 扩散数据格式转换 · Diffusion-weighted DICOM Import (DWIConvert)

> 在受支持的 DICOM、NRRD 和 FSL 表示之间转换扩散数据并核对梯度。

<!-- match: dwi转换 扩散转换 DWI导入 bval bvec 梯度表 dwi convert diffusion weighted NRRD -->

**输入与结果**　单一扩散采集或成套体数据与梯度 → 指定格式的输出和相关梯度信息。

**先查接口**　内置 CLI。通过 `run_slicer_module` 用 `action=inspect` 检查 `DWIConvert`。常用字段有 `conversionMode`、`inputDicomDirectory`、`inputVolume`、`fslNIFTIFile`、`inputBValues`、`inputBVectors`、`outputVolume`、`outputNiftiFile`、`outputBValues`、`outputBVectors`。按当前检查结果区分输入、参数和输出。

**面板操作**　先检查该版本支持的转换方向，再按一种方向提供相应输入及独立输出。涉及文件时只使用已授权位置。

**结果检查**　核对图像分量数、梯度数、b 值、测量坐标系和方向。遇到不支持的厂商格式或信息缺失应暂停。

**容易混淆**　不要从不同检查拼装梯度，也不凭结果能加载判定转换正确。本页仅覆盖内置格式转换。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[导入与选择序列](DICOM.md) · [检查场景与数据层级](Data.md) · [检查源体和窗宽窗位](Volumes.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/latest/user_guide/modules/dwiconvert.html) · [返回手册](../../PROTOCOL.md)
