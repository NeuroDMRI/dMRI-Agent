---
name: 3D Slicer 教程案例
description: >
  Slicer case workflows from the Chinese 5.6.2 tutorial. Use for data import,
  3D reconstruction, skull and hematoma drafts, DWI and DTI, tractography,
  CT/MR registration and head alignment. Read only the matching case.
version: 1.0.0
type: workflow
---

# 3D Slicer 教程案例

本索引按《3D Slicer 使用教程》5.6.2 版原书顺序组织，共 4 章、21 节、88 个小节。各案例以文字说明步骤与核对方法，附 [30 张可单独打开的原图](code_templates/figures/INDEX.md)。打开案例即可阅读，未打开的图不随正文传给模型。

## 适用范围

先按目标找案例。需要理解工具、参数、按钮或备选方法时查询共享手册 `SLICER_MANUAL`。案例中沿用的名称可能来自旧版 Slicer 或扩展，实际可用操作以本机工具和用户授权为准。用于教学与研究，结果须经专业复核。

## 输入契约

明确应交付的是视图、分割、网格、标量图、测量、流线还是配准后的影像。检查已加载数据、模态、几何、变换和已有结果。优先复用已验证的中间产物。解释步骤时无需访问现场。

## 输出契约

报告实际执行的步骤、输出节点、参数、单位、复核结果与未完成的工作。只在实际写入后提供保存路径。调出面板、看过预览、计算完成和验证通过应分别记录。

## 工作流

1. 按任务检索 `slicer_case(query="胼胝体纤维束")`，或直接读取 `slicer_case(section="2.4")`。可细到 `2.4.4`，也可用逗号一次读最多三项。无此工具时用 `load_protocol_resource` 和下列链接中的相对路径。
2. 先读输入与停止条件。核对当前模块的实际接口。确定的设置、计算和数值读回优先在已有本地工具内合并执行。需要选点、画边界、判断几何或检查结果时切回实时视图。无对应权限时说明接管步骤。
3. 仅在文字无法消除歧义时，按图号打开原图，例如 `slicer_case(figure="2-4-16")`。教材图不能作为当前患者的视图、空间坐标、阈值或默认勾选状态。
4. 执行完当前目标即停止，不顺带导出、安装扩展或启动下一章。

### 常见组合请求

| 请求 | 从哪里开始 | 关键判断 |
| --- | --- | --- |
| 从 CT 重建颅骨和血肿 | [双目标 CT](code_templates/routes/ct-pair.md) | 两份独立草稿，分别验证 |
| 从 DWI 得到 FA、全脑束或胼胝体束 | [扩散处理](code_templates/routes/dti.md) | 根据已有结果决定从哪一步开始 |
| 把两套图像对齐或把头摆正 | [配准选择](code_templates/routes/align.md) | 先确定固定体、移动体或解剖基准 |

### 第1章　软件简介与数据操作

- [1.1　认识 Slicer、安装与操作界面](code_templates/cases/1.1.md)
- [1.2　获取影像与下载公开样例](code_templates/cases/1.2.md)
- [1.3　导入影像、保存场景与恢复工作](code_templates/cases/1.3.md)

### 第2章　三维重建与组织分割

- [2.1　用体绘制观察组织并隐藏遮挡](code_templates/cases/2.1.md)
- [2.2　用图谱剥离颅骨并生成脑掩膜](code_templates/cases/2.2.md)
- [2.3　用去骨后的体数据展示皮质外观](code_templates/cases/2.3.md)
- [2.4　从头颅 CT 重建血肿候选、统计并回读](code_templates/cases/2.4.md)
- [2.5　清除头托或背板，保留目标轮廓](code_templates/cases/2.5.md)
- [2.6　从 CT 创建独立颅骨分割和三维表面](code_templates/cases/2.6.md)
- [2.7　用比例尺估测或用两点测量距离](code_templates/cases/2.7.md)

### 第3章　弥散张量成像

- [3.1　区分 DWI 与 DTI，导入扩散序列并转换格式](code_templates/cases/3.1.md)
- [3.2　由 DWI 生成基线图和脑组织掩膜](code_templates/cases/3.2.md)
- [3.3　在脑掩膜内拟合弥散张量](code_templates/cases/3.3.md)
- [3.4　在切片上显示张量方向与图符](code_templates/cases/3.4.md)
- [3.5　生成 FA 或 MD 标量图，叠加并测值](code_templates/cases/3.5.md)
- [3.6　以全脑掩膜播种并生成流线束](code_templates/cases/3.6.md)
- [3.7　绘制胼胝体 ROI 并从中追踪流线](code_templates/cases/3.7.md)

### 第4章　图像配准

- [4.1　用 Transforms 手动对齐 T1 与 CT](code_templates/cases/4.1.md)
- [4.2　自动配准 CT 与 T1，选择 BRAINS 或 Elastix](code_templates/cases/4.2.md)
- [4.3　用成对标志点配准并检查残差](code_templates/cases/4.3.md)
- [4.4　调正头颅 CT 中线，区分手动旋转与 AC–PC 定向](code_templates/cases/4.4.md)

## 质量控制

每节末尾列出验证和停止条件。空间操作检查世界坐标、方向与父变换，分割检查覆盖、邻层和其他分段，数值核对实际输入与单位。每次编辑后重算受影响的指标。[版本差异与原书勘误](code_templates/notes.md)列出直接影响选择的图文差异。

## 失败边界

缺失扩展、数据身份不明、目标边界无可靠依据、变换方向不确定或结果未通过检查时，保留上一个可信状态并说明原因。不得自行替换研究方法，不能把缺少候选解释为排除病变。

## 隐私边界

原图来自用户提供的教材，可能含医学影像和示例标签，只用于获授权的教学或研究。默认只读文字。仅在图像输入获准且该图允许发送时向模型提供单图。不得把当前病例、密钥、机构登录信息加入案例包。

## 测试契约

用[来源映射](code_templates/source-map.json)核对原书正文块、图题和媒体文件摘要。核验每个小节与链接，比较文字查询、单图请求和实时视图的区别。算法测试另用获准数据，案例收录不代表已在所有版本或病例上验证。
