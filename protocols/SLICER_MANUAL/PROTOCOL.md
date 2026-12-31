---
name: Slicer Operations Manual
description: >
  Shared reference for 3D Slicer. Find built-in modules and Segment Editor
  effects by task, check parameters and controls, prepare panels, operate
  scenes, and verify results. Read only the relevant section. Can accompany
  any case protocol. Includes display, ROI, registration and measurements.
version: 1.1.0
type: supplement
---

# 3D Slicer 操作手册

## 适用范围

这份手册介绍常用模块能做什么、如何调用、怎样检查结果。它可以单独查阅，也可与任一案例 Protocol 共用。保留案例指定的方法、顺序和用户要求。解释界面无需启动处理流程。

## 输入契约

先确定用户要的是解释、检查、打开面板、填写参数、实际运行、展示还是验证。结合当前版本、节点 ID、输入类型、目标产物和授权范围选择操作。重大歧义或需要人工标记时，通过可用的提问工具或对话澄清。

## 输出契约

说明完成到哪一步、结果在哪里、用什么证据验证，列出仍待核对的事项。区分面板已打开、参数已填写、计算已结束与结果已验证。实际生成结果后再报告节点 ID 或保存路径。

## 工作流

1. 已知模块时直接点下方链接。Agent 可调用 `slicer_manual(module="SegmentEditor", section="Islands")`，或用 `load_protocol_resource` 读取链接中相对于本页的路径。无需逐页加载。
2. 不知道模块时按用户想得到的结果查找，例如 `slicer_manual(query="只画了几层，补全中间层")`。需要比较时一次读取最多三页，如 `slicer_manual(module="CropVolume,VolumeRendering")`。
3. 优先使用当前模式提供的本地接口。先核对已安装模块的字段与单位。可用时调用 `run_slicer_module(action="inspect", module=...)`。使用已有的批量工具执行确定步骤，在分支、需要定位、结果不符或需要复核时停下。面板说明不授予执行权限。
4. 界面交互优先按作用名、控件状态和参数定位。仅遇到图形歧义时打开[图标示例](code_templates/figures/tools.png)或单独请求 `slicer_manual(figure="tools")`。示例只说明界面，操作当前病例时另取实时视图。
5. [场景操作与原有专题](code_templates/INDEX.md) 包含节点管理、前台准备、空间关系、数据保存、视觉检查和错误处理。涉及扩展的旧专题使用前另查安装情况。按需读相关段落。

### 按目标选工具

| 用户想做的事 | 先查什么 | 选择依据 |
| --- | --- | --- |
| 指定纤维束或按 ROI 选束 | [纤维追踪扩展](code_templates/modules/tractography.md) 的 NamedBundles、BundleSelection | 分清新追踪、已有流线筛选和标准束识别。先核对 SlicerDMRI 的可用功能 |
| 从 CT 看颅骨 | VolumeRendering、SegmentEditor、Segmentations | 临时查看、可编辑掩膜、独立网格是三种交付物 |
| 阈值选多了 | SegmentEditor 里的 Islands、Grow from seeds、Scissors | 先看是否连通，是否已有种子或明确剪切范围 |
| 隔层画轮廓 | SegmentEditor 里的 Fill between slices | 已有完整的分段轮廓才可插值 |
| 裁掉周围的部分 | VolumeRendering、CropVolume、Scissors、DynamicModeler | 分别影响显示、新体、分段、网格 |
| 两次测得的体积不同 | SegmentStatistics、Segmentations、Transforms | 核对测量表示、几何与变换 |
| 配准后仍然错位 | Transforms、CompareVolumes、CheckerBoardFilter | 先看方向、参考网格和叠加，不要直接再跑一次 |

## 39 个出厂模块

在 macOS 版 3D Slicer 5.12.3 中核对内置标记与标识符。下列链接使用内部名称，页首列出界面标题。每页说明输入输出、操作入口、检查方法、常见误用和相关模块。

### 数据与显示

- [SampleData](code_templates/modules/SampleData.md)　加载公开样例
- [DICOM](code_templates/modules/DICOM.md)　导入与选择序列
- [Data](code_templates/modules/Data.md)　检查场景与数据层级
- [Volumes](code_templates/modules/Volumes.md)　检查源体和窗宽窗位
- [ViewControllers](code_templates/modules/ViewControllers.md)　切片叠加与三维视图
- [Reformat](code_templates/modules/Reformat.md)　斜切与切面方向
- [Colors](code_templates/modules/Colors.md)　管理色表
- [CompareVolumes](code_templates/modules/CompareVolumes.md)　多体并排比较
- [VolumeRendering](code_templates/modules/VolumeRendering.md)　体绘制

### 标记、分割与统计

- [Markups](code_templates/modules/Markups.md)　点、线、曲线、平面与 ROI
- [CropVolume](code_templates/modules/CropVolume.md)　裁剪与调整采样网格
- [SegmentEditor](code_templates/modules/SegmentEditor.md)　编辑分割
- [Segmentations](code_templates/modules/Segmentations.md)　管理分割与格式转换
- [SegmentStatistics](code_templates/modules/SegmentStatistics.md)　统计分割指标

### 配准与重采样

- [Transforms](code_templates/modules/Transforms.md)　检查和应用空间变换
- [LandmarkRegistration](code_templates/modules/LandmarkRegistration.md)　交互式标点配准
- [FiducialRegistration](code_templates/modules/FiducialRegistration.md)　用对应点拟合变换
- [BRAINSFit](code_templates/modules/BRAINSFit.md)　按图像内容自动配准
- [ResampleScalarVectorDWIVolume](code_templates/modules/ResampleScalarVectorDWIVolume.md)　按参考体重采样
- [ResampleScalarVolume](code_templates/modules/ResampleScalarVolume.md)　只调整标量体间距
- [BRAINSResample](code_templates/modules/BRAINSResample.md)　应用已有配准结果
- [CheckerBoardFilter](code_templates/modules/CheckerBoardFilter.md)　棋盘格对齐检查

### 体数据处理

- [ThresholdScalarVolume](code_templates/modules/ThresholdScalarVolume.md)　按阈值替换体素值
- [MaskScalarVolume](code_templates/modules/MaskScalarVolume.md)　按标签遮罩标量体
- [GaussianBlurImageFilter](code_templates/modules/GaussianBlurImageFilter.md)　高斯平滑体数据
- [MedianImageFilter](code_templates/modules/MedianImageFilter.md)　中值滤波
- [N4ITKBiasFieldCorrection](code_templates/modules/N4ITKBiasFieldCorrection.md)　校正 MRI 强度不均
- [DWIConvert](code_templates/modules/DWIConvert.md)　扩散数据格式转换

### 表面与模型

- [Models](code_templates/modules/Models.md)　查看与管理表面模型
- [SurfaceToolbox](code_templates/modules/SurfaceToolbox.md)　处理网格质量
- [DynamicModeler](code_templates/modules/DynamicModeler.md)　按平面或曲线切网格
- [GrayscaleModelMaker](code_templates/modules/GrayscaleModelMaker.md)　从连续灰度取等值面
- [ModelMaker](code_templates/modules/ModelMaker.md)　从离散标签生成模型

### 测量与展示

- [LineProfile](code_templates/modules/LineProfile.md)　沿线采样灰度
- [Tables](code_templates/modules/Tables.md)　查看与整理表格
- [Plots](code_templates/modules/Plots.md)　绘制线图与柱状图
- [Sequences](code_templates/modules/Sequences.md)　浏览动态数据和多帧
- [ScreenCapture](code_templates/modules/ScreenCapture.md)　导出视图图像和序列
- [Endoscopy](code_templates/modules/Endoscopy.md)　沿曲线移动三维相机

## 质量控制

先查本机版本和节点，再检查单位、父变换、网格与实际输出。原生界面和已验证的安装版本优先。使用现有授权，按任务核对显示效果或数值，不为外观反复试错。截图路径本身不能证明看过图，技术检查不能代替临床复核。

## 失败边界

尊重取消和被拒绝的动作。不要清空场景、另开实例、猜关键参数、私换算法或在准备面板时擅自运行。失败后先读状态，避免重复提交。能力不足时说明可行的人工步骤。详见[组合操作与证据](code_templates/topics/composition.md)。

## 隐私边界

手册和日志不写入密钥、身份信息或病例截图。示意图使用合成数据。检查实时视图前遵循当前隐私设置，仅发送必要内容。模型收到的参考图不能用于病例定位。

## 测试契约

核对注册、打包、链接、按需检索、本机模块和参数。单独验证面板准备不触发计算。参考[一次调用与复核点示例](code_templates/examples/ct-draft.md)，在公开样例或合成数据上检查实际结果。
