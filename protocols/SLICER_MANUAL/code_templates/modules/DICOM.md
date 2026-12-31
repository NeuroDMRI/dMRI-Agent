# 导入与选择序列 · DICOM

> 按检查和序列区分 CT、MR、定位像与重建系列，并加载指定数据。

<!-- match: 导入 序列 多序列 同名 series 检查序列 导出DICOM 加载DICOM dicom browser -->

**输入与结果**　获准访问的 DICOM 目录或已索引序列 → 本地数据库条目和载入场景的节点。

**先查接口**　已知并确认序列时，通过 `DICOMLib.DICOMUtils` 的 `importDicom` 和 `loadSeriesByUID` 分开处理入库与加载。可用临时数据库隔离测试。

**面板操作**　打开 DICOM Browser → Import，选择目录后按研究和序列筛选。核对模态、重建方式、切片数和间距再 Load。对多个候选先请操作者选择。

**结果检查**　检查加载警告、实际节点类型、层序方向、层间距和范围。入库成功后还要确认已加载。

**容易混淆**　不要自动发送身份字段或整库。数据库导入、DICOM 导出和场景保存各有副作用。扩散序列还要核对梯度。

**受限图形模式**　可查本页。当前没有该模块的专用执行动作。

**关联模块**　[检查场景与数据层级](Data.md) · [检查源体和窗宽窗位](Volumes.md) · [扩散数据格式转换](DWIConvert.md)

[Slicer 模块说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/dicom.html) · [返回手册](../../PROTOCOL.md)
