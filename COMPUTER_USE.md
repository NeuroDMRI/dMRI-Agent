# SlicerAgent 的 Computer Use 开发预览

在 3D Slicer 内，模型可以检查视图、读取体素、修改一个独立分割草稿，再回看叠加图或三维表面。保留原有 dMRI 工作流和模块标识 `DMRIAgentSlicer`。此版本用于研究软件测试，结果需要人工检查。

在已有 `.venv` 的源码目录中，macOS 用户可以双击 `SlicerAgent.command` 打开空白场景，也可以执行 `.venv/bin/python scripts/slicer_preview.py`。在 **设置 → 通用** 配置模型、密钥和工作区，在 **设置 → 对话** 选择语言、工作模式、上下文长度和图像查看。

## 病例库

在 SlicerAgent 左栏底部点一次 **病例库**（英文界面为 **Cases**），打开独立窗口。关闭后入口收起。未使用此功能时，加载影像和普通的 Slicer 保存都不会创建病例。手动操作无需连接模型。

### 保存当前结果

1. 在“保存至”选 **新建病例** 并填写名称，或选已有病例，追加一个独立版本。默认使用 **完整场景**，包括 Slicer 随场景保存的隐藏数据。先核对场景内是否混有其他病例。
2. 只想保存部分结果时，选 **手动挑选**。点行核对原名、类型、分区、来源或预览，勾选要保留的数据。需要参考 CT 时请同时勾选。必要的父变换会自动加入。下方会提示自动加入的变换及未选的参考数据。
3. 点 **保存病例**。两种方式每个版本都只生成一个 `.mrb`，无须给各项另选文件格式。手动挑选使用独立场景，保留所选节点之间的引用、空间变换和相关显示设置。要保留完整布局、插件参数或场景层级，请选完整场景。保存失败时不会自动扩大保存范围。
4. 影像缩略图取中间切片，分割和模型使用简化投影。各项预览的比例和方向可能不同，仅用于辨认数据。病例库显示名可以修改，Slicer 节点保留原名。

[完整场景](assets/cases/cases-mrb.png) · [手动挑选](assets/cases/cases-save.png)

### 历史病例

点 **历史病例**，按编号、名称或备注查找，核对病例短码和版本。列表用来预览内容。点 **加载病例**，这个版本的所有数据会一次性作为副本加入当前场景，保留原来的数据。为防止混淆不同病人的影像，建议在空场景中打开。库内数据缺失或被改动时会停止加载。

需要单独的文件时，点 **另存 MRB…**，选择病例库以外的新文件名。可以直接在另一台安装了相应扩展的 3D Slicer 上打开该文件。病例库的标题、备注、显示名、缩略图和版本历史保存在本机索引中。导出文件仍可能含患者信息，传输前请核对。旧版分散保存的记录也可以一次加载，原文件不会自动改写。如需转换，请在空场景中加载旧版，再保存为新版本。

修改名称、备注或显示名后点 **保存说明**。病例名称和备注适用于该病例全部版本，条目显示名仅用于当前版本。[查看历史病例窗口](assets/cases/cases-history.png)

### 在对话里操作

- “把当前场景保存为新病例 DEMO-07。”
- “只保存 003 影像和 Segmentation_2，作为 DEMO-07 的新版本。”
- “在病例库查找 DEMO-07，列出第一版有哪些数据。”
- “加载 DEMO-07 的第二版。”

[病例库 Skill](protocols/SLICER_CASE_LIBRARY/code_templates/slicer-case-library/SKILL.md) 会随主 Agent 加载，不必手动指定协议。也可以在协议列表里选 [SLICER_CASE_LIBRARY](protocols/SLICER_CASE_LIBRARY/PROTOCOL.md) 查看用例。

- `slicer_case_library` 读取当前场景、查找版本、检查内容和修改说明，并兼容旧的保存与加载调用。
- `slicer_case_save` 默认保存完整场景。传入节点 ID 列表时只保存所选数据和必要的空间变换。新建时未指定名称则用本机时间命名。追加版本用已有的病例标识。
- `slicer_case_load` 按版本标识一次导入整份病例，返回导入的新节点 ID。指定版本优先，只说加载某个病例时默认取该病例最新版本。同名病例需要先区分。

这三个工具与手动界面共用本地病例库和版本记录，沿用当前的审批设置。标题、原名、分区名称和详情等文字可能进入模型对话，使用前请脱敏。工具不会将影像、缩略图或归档路径作为文件传给模型。单独使用其他视觉或文件工具时仍需注意其数据范围。

### 存储和验证

默认目录为用户主目录下的 `SlicerAgent Local Cases`。需要换目录时在启动 Slicer 前设置环境变量 `SLICER_AGENT_CASES_DIR` 为绝对路径，已有记录不会自动迁移。若要保留已有库的版本历史，可以显式指向原目录。需要独立副本时，在空场景里打开导出的 MRB，再主动保存为新病例。不要只复制 SQLite 索引或手工改名子目录。退出 Slicer 后整体备份目录。仅用于本地研究，未提供医疗档案系统级的权限、审计或独立加密。

从项目根目录运行 `.venv/bin/python tests/case_library_smoke.py` 检查真实 Slicer 窗口、存取和几何数据，再运行 `.venv/bin/python tests/panel_smoke.py --library` 检查本地模拟模型的病例工具、版本选择和审批流程。两者均使用临时病例目录和合成数据。

## 先点种子，再看生长结果

让 Red 显示目标切片，直接输入下面的请求。想逐笔检查时，可切换到 **逐次审批**。

> 在当前 Red 切片上，用 Grow from seeds 分割颅内最明显的那片不规则高亮区。先画种子，给我看预览，只保留这一层的草稿。

模型在目标厚实、均匀的内部放小点或短笔画，在周围容易误选的区域放背景点。笔刷需要完整落在同一类组织内。审批卡片以绿色标记目标、红色标记背景。若目标不清楚，请先人工指明位置。

1. `slicer_grow(stage="preview")` 将两类笔画放入临时分段，调用 Segment Editor 原生 [Grow from seeds](https://slicer.readthedocs.io/en/latest/user_guide/modules/segmenteditor.html#grow-from-seeds)。模型收到候选叠加图，草稿保持不变。
2. 生长越界时在溢出区域内部补背景点，漏选时在遗漏部分内部补目标点。直接用预览返回的帧调用 `refine`。种子放错时重新预览。任何新观察、其他动作或回合切换都会使旧预览失效。
3. `apply` 将已预览的候选并入独立草稿，支持一次撤销。`discard` 丢弃候选。默认 `slice` 只保留与源体对齐的当前层。明确指定 `local_3d` 时，保留原生算法在种子周围有限区域的三维结果，需检查其他切片和截断边缘。

### 单层公开样例对照

用同一个 ICH-ADAPT2 公开样例的 K=20 层和 CT-Brain 窗位进行软件测试。切片与窗位由测试程序预设，模型自行选择笔画。橙色对照由 Flash 的 32 点轮廓和本地代码生成，代码在轮廓向外 6 mm 范围内按该样例的灰度和连通性调整边界。此对照依赖模型初稿，没有人工参考标注。

| 做法 | 单层体素数 | 与橙色对照的 Dice |
| --- | ---: | ---: |
| 首轮 Flash 补过背景点后的原生生长 | 10,702 | 0.793 |
| 固定其余参数，只移动两个目标点 | 10,417 | 0.800 |
| 固定其余参数，只移动两个背景点 | 7,668 | 0.931 |
| 加入内部选点提示和有效图像范围后的独立复测 | 7,892 | 0.899 |

首轮 13 个有效点的渲染中心与请求整数像素位置最大偏差约 0.35 像素。该值只检查落点映射。复测使用 3 笔前景和 4 笔背景，原始 CT 不变。结果只反映当前切片，无法从一次复测推断模型识别能力或临床准确率。

## 直接说任务

在输入框里描述需要的结果。支持视觉的模型可按需组合图形操作、原生模块、Slicer Python 和外部 Shell。关闭设置中的视觉输入或使用文本模型时，仍可以使用代码和常规工具。无需手动选择工具组合。

拖入一个或多个本机文件或文件夹，路径会插入输入框的光标位置。拖入时只填写文字，不自动发送、加载或更换工作区。发送前可以检查路径中是否含有敏感信息。工作区与开发者署名在设置中。

顶栏的回转箭头可撤销最近的分割草稿编辑。进入 SlicerAgent 时，面板会临时隐藏 Data Probe。切换到其他模块时恢复原来的显示状态。

### 三种审批方式

| 选项 | 执行前如何处理 |
| --- | --- |
| 自动审批（默认） | 每次工具调用都由同一模型单独评估用户授权和实际影响。低风险放行，范围不明时转人工，明确越界或高风险时拒绝。评审服务异常或返回格式错误时本次操作停止。 |
| 逐次审批 | 保留原来的逐项确认流程。只读查询通常无需确认，标记为需要审批的操作会显示确认卡。 |
| 无需审批 | 跳过工具和计划确认，也不请求风险评审。代码仍可能更改原始数据或工作区外的文件。 |

实现借鉴 [DeepSeek Harness Auto Review](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/experimental/auto-review/README.md)。评审请求包含当前用户指令、会话内相关历史指令、历史工具参数和本次请求，额外消耗模型用量。调用记录以工具调用 ID 关联风险、理由、耗时和执行结果。一次批处理整体评审，内部每个指令无需独立请求。评审模型也可能误判。重要数据应保留副本。

自动审批会额外核对文件访问范围。工作区之外的显式路径、路径无法确定的 Shell 调用及部分动态目录访问会转人工。该检查无法提供操作系统级隔离。

三种模式都保留首次共享图像的确认。询问一般知识无需发图。授权仅限当前会话，关闭视觉或结束会话后停止。检查模型服务商是否允许接收所用数据。草稿撤销只覆盖受支持的草稿编辑，任意代码或外部文件更改需要单独处理。

### 图形操作和代码

Slicer Python 可在一次调用内执行重复步骤和读回。以下示例的 `volume` 与 `tensor` 必须来自当前场景。体绘制的 `cut_front` 仅用于要求前部截断时，表示沿 RAS 正前方移除的显示比例。实际比例和预设由本次任务确定。

```python
from DMRIAgentLib import slicer_agent as sa

# 二选一，分别用于体绘制或张量图符
__execResult = sa.show_volume(volume, "CT-Soft-Tissue", cut_front=0.25)
# __execResult = sa.show_tensor_glyphs(tensor, "Red")
```

体绘制调用返回目标、显示节点、裁剪状态和 ROI。张量调用会切换到 Volumes 并改变切片图层，返回方向、图符类型和切片上实际生成的图形单元数。

图形操作范围仅限 3D Slicer。外部 Shell 在独立进程里运行。操作当前场景可用 `mcp_slicer_execute_python_code`，设置工具参数 `preview="Red"` 或 `preview="3D"` 即可同时返回执行回执和新视图。切换工具不会把外部 Python 进程变成 Slicer 内部解释器。

例如，模型观察切片后可以在一次 Slicer Python 调用里执行以下代码。运行时需要用实际帧标识、已核对的原始值和连通区内部坐标替换示例变量。

```python
from DMRIAgentLib import slicer_agent as sa

__execResult = (sa.segment_editor(frame)
                .threshold(low, high)
                .keep_selected_island(x, y)
                .show_3d(0.8)
                .apply())
```

也可用 `.polygon(points, erase=False)` 或 `.paint(start, radius_mm, end=None, erase=False)`。这些方法限定在当前会话所观察的背景体上。还可用 `slicer_batch` 完成相同的固定操作。每批最多 12 步，整个请求上限 4096 字节。在内存完成所有掩膜步骤后一次写入并逐体素读回。三维显示和预览在提交后执行，失败时查看 `surface_error` 或 `preview_error`，避免重复提交。任意代码或 Shell 对已有节点和文件的修改不受草稿撤销保护。

## 按任务读取教材案例

[SLICER_CASES](protocols/SLICER_CASES/PROTOCOL.md) 是独立的案例 Protocol。书中 4 章、21 节、88 个小节保留原编号，正文按操作目的整理。21 节包含基础知识和配置说明。按任务选择所需流程，无需从头执行。

| 用户目标 | 读取方式 |
| --- | --- |
| 先看章节和组合任务 | `slicer_case()` |
| 从 CT 重建出颅骨和血肿 | `slicer_case(section="ct-pair")` |
| 只看血肿操作步骤 | `slicer_case(section="2.4.4")` |
| 比较脑掩膜、张量和 FA 的输入输出 | `slicer_case(section="3.2,3.3,3.5")` |
| 找到胼胝体播种方法 | `slicer_case(query="胼胝体纤维束")` |
| 核对图中的连通区选项 | `slicer_case(figure="2-4-16")` |

第 1.1 节较长，查询此节先返回小节目录。其余节号返回对应正文。图像只在单独请求、启用图像输入且模型支持时附带一次。原书图没有当前场景的帧标识。需要直接操作时先获得实时视图。扩展依赖、旧界面差异和待复核项见[勘误](protocols/SLICER_CASES/code_templates/notes.md)。

## 查阅内置模块手册

[SLICER_MANUAL](protocols/SLICER_MANUAL/PROTOCOL.md) 是一个可与案例共用的补充 Protocol。主文档按任务和模块索引，39 个出厂模块各有独立的 Markdown。原有场景专题、案例与辅助代码继续保留。旧专题提到的扩展不计入 39 个模块。

| 需求 | 一次查询 |
| --- | --- |
| 不知道能用什么，先看模块列表 | `slicer_manual()` |
| 根据目的找备选方法 | `slicer_manual(query="灰度接近，阈值分不开")` |
| 比较几个模块的适用范围 | `slicer_manual(module="CropVolume,VolumeRendering,DynamicModeler")` |
| 区分点选保留和保留最大块 | `slicer_manual(module="SegmentEditor", section="Islands")` |
| 看合成数据界面图 | `slicer_manual(figure="islands")` |

工具从主文档链接建立本地索引，按名称、中文描述、效果和参数匹配。普通查询只返回文字，包含的路径不会触发图片加载。视觉输入可用时可单独请求 `tools`、`threshold`、`islands` 或 `scissors`。示意图只在紧随查询的模型请求中附带，不产生可供操作的帧标识。

以[双目标 CT 示例](protocols/SLICER_MANUAL/code_templates/examples/ct-draft.md)为例，阈值、候选筛选和表面生成等固定操作由本地代码执行。未知功能可以查，能否实际操作仍受当前工具限制。查阅手册本身不读取场景，也无需共享视图。

## 指定纤维束

已载入全脑流线和经过配准核对的分段时，可以直接说以下任一需求。

> 选出经过 A 和 B、避开 C 的纤维，先告诉我有多少条。
>
> 只保留两个端点分别落在 A 和 B 的纤维，单独显示，保留原数据。

在 Slicer Python 中调用 `sa.select_fibers`，一次组合多条条件。每个 ROI 用标签图的节点 ID 和正整数标签值，或分割节点 ID 和二值分段 ID 指定。流线没有固定方向，交换两个端区的顺序应得到相同结果。途经条件检查连续折线穿过的体素，单点相切不计入。途经区域必须全部满足，排除区域命中任意一个就去除。预览只统计数量。正式运行创建独立节点，空结果保留原场景。非线性父变换需要先确认共同空间。

在 Slicer 中通过 `slicer_manual(module="tractography", section="BundleSelection")` 读取接口，只需要确认名称和侧别时读 `NamedBundles`。运行 `sa.tractography_capabilities()` 可检查当前 Slicer 的架构、扩展模块和 Python 包。该检查不会安装依赖、下载权重或加载 PyTorch。

### 本地 TractCloud 分束

> 帮我重建左侧皮质脊髓束

加载同一受试者的全脑 FiberBundle 和已对齐的 0/1 全脑掩膜标签图，使用上述输入。Agent 可以用 `slicer_bundle` 从已有流线中选择目标束，保留源数据并创建或核验独立可见的候选节点。已有其他可见束可能遮挡结果，可按需调整源束的可见性。

只有已加载的单壳 DWI 时，可直接传入 DWI 节点 ID 并省略 `reference_id`。教程预设要求原始坐标、基线和 b=1000±100 的单壳数据，检查梯度与张量拟合秩。它在本机依次执行 SlicerDMRI 脑掩膜、WLS 张量估计和全脑播种，使用 2 mm 规则网格、0.5 mm 步长、FA 0.30/0.25。新增的全脑纤维和掩膜可供后续任务复用，即使后续分束失败也会保留。该预设未包含运动及畸变校正。其他采集方案应选择与数据匹配的追踪流程。

一次场景名称查询即可取得扩散数据、全脑纤维与标签图的 ID。DWI 摘要将总采集数拆分为基线和扩散加权体积，梯度表包含基线行。分束工具在 Slicer 内部回读新节点并逐条核对所选源流线、点序、变换、包围盒和可见性，CST 还统计上端点的侧别。常规重建可直接依据回读汇报。若证据缺失、结果矛盾、场景已变化或用户另有要求，仍可继续检查。自动审批逐次独立执行，不复用上次批准。会话只保留必要的计时与核验摘要，完整性能数据保存在工具日志中。

**同一场景的后续请求**　提取左侧后再提取右侧或其他束时，可继续指定同一 DWI 或已生成的全脑束和匹配掩膜。Slicer 记录最近一次追踪的来源和输入摘要。后端进程仅在内存中暂存最近一次全脑分类的类别编号，最多 16 MiB。切换会话、节点或输入内容会使分类缓存失效。每次都重新核对输入，计算侧别并回读输出。重复提取同一侧时，已可见且点序、位置和来源一致的结果直接复用。经用户编辑或隐藏的结果保持原状，需要时另建候选。每次调用仍按当前审批策略执行。

**多份数据**　查看 `kind`、`dwi_id`、`source_id` 与 `reference_id`。已经筛选过的候选束不能充当全脑输入。来源明确冲突或与脑掩膜明显不重合时停止。没有关联记录的导入束应核对来源，空间重合不能证明同一受试者。梯度缺失、非基线方向为零或上游 DWI 已变更时会返回错误或重新追踪。上端点在中线容差内的 CST 候选保留为不确定。

本地独立进程固定使用 CPU、最多 4 个 PyTorch 线程和随机种子 2026。Slicer 仅暂存 RAS 几何和掩膜，计算结束后删除临时输入。如果计算时更改了源束、脑掩膜或其坐标变换，Agent 拒绝回写。此路径不会向对话模型发送体素和流线坐标。模型可看到节点信息、处理摘要和数量。

[TractCloud 的类别表](https://github.com/SlicerDMRI/TractCloud/blob/94de6275d07d7b5eeb50e4cd4d6e85fde29d5fb0/src/tractcloud/tract_mapping.py)中 CST 没有侧别。工具用全脑掩膜估计正中面，结合整条流线及上部的 RAS 分布筛选。严格侧别筛选当前仅开放 CST，其他类别使用 `both` 获取原始类别。脑掩膜截断、明显倾斜、空间不符时需先核实。分类和侧别检查无法证明每条流线都是完整的解剖束。图谱标注或专家复核仍然必要。

**独立安装**　从项目根目录运行 `python -m backend.tractcloud_setup --install` 以新建专用 Python 环境并下载依赖与模型。使用同一项目的 Python 3.11 环境。已有安装只需 `python -m backend.tractcloud_setup` 检查依赖和三个资产的校验值。默认目录是 Agent 的状态目录下的 `tractcloud-cpu`，可通过 `SLICERAGENT_TRACTCLOUD_HOME` 指定绝对路径。此路径独立于 Slicer 内的 TractCloud 面板。一般工具调用不安装依赖。当前在 macOS ARM64 外部 Python 和 x86_64 Slicer 5.12.3 上实测，其余平台仍需验证。

### 数据和部署选择

| 已有输入 | 建议路径 | 验收重点 |
| --- | --- | --- |
| 全脑流线和 ROI | SlicerDMRI 载入后在 CPU 上筛选 | 确认两个端点、必经区和排除区，复核源空间与结果数量 |
| 张量或 DWI，尚无流线 | 根据输入和研究方案选用张量追踪或独立的 UKFTractography，再筛选 | 确认梯度、配准、种子与掩膜，记录追踪参数 |
| 只指定标准束名称 | 优先复用已验证的图谱分束。可运行 [TractCloud](https://github.com/SlicerDMRI/TractCloud) 或 [WMA](https://github.com/SlicerDMRI/whitematteranalysis) | 核实标签和左右侧定义，避免把双侧结果标成单侧 |
| 需要侧别掩膜或束方向图 | 按需评估 [TractSeg](https://github.com/MIC-DKFZ/TractSeg) | 区分掩膜、方向图和追踪生成的流线，核验方向和坐标回写 |

AI 模型按需安装，SlicerAgent 开发包不包含相应权重。建议在独立的本地进程安装经过验证的版本，保存输入、模型版本、设备、输出和质控记录。Windows、Linux、macOS 优先验证 CPU 基线，再按实际环境测试 CUDA。Slicer 与外部进程的架构可能不同。不要在设备不可用时悄悄切换追踪方法。

如果没有适用的定义，请先提供可靠的 ROI 或图谱。计算代理 ROI 可用于测软件行为，无法确认特定解剖束。新追踪和筛选已有流线的覆盖范围可能不同。

## 一句话测试颅骨和血肿重建

在已准备好环境和样例的 macOS 源码目录，双击 `SlicerAgent-ICH.command`。也可以运行 `.venv/bin/python scripts/slicer_preview.py --ich`。启动器打开 Slicer 的 MONAIAuto3DSeg 扩展登记的公开样例 [ICH-ADAPT2](https://github.com/lassoan/SlicerMONAIAuto3DSeg/blob/main/MONAIAuto3DSeg/MONAIAuto3DSeg.py)，无需安装该扩展或下载模型权重。首次使用请在齿轮里配置 DeepSeek Flash。启用视觉输入后直接发送下面这句话。

> 从CT重建出颅骨和血肿

模型按任务选择工具，首次发图仍需确认。复核输出时，留意背景 CT、当前切片和高密度区域。操作过程采用教程第 2.4 和 2.6 节的模块顺序，模型根据工具回执决定下一步。模块在当前面板内通过原生接口执行，无需人工切换页面。

1. **Volumes** 应用 CT-Brain 预设，定位可供复核的高密度区域并把切片移至其中。要求输入为未套用变换、近轴位、原始强度接近 CT 的单通道体数据，最多 67,108,864 个体素。请关闭前景叠加。仅靠数值范围无法验证扫描类型或 HU 标定。
2. **Segment Editor** 使用独立的编辑参数和分割节点。颅骨草稿采用原始值 350 至全卷最大值，先排除头部轮廓之外的床板及支架，再用 Islands 保留最大连通区。浅色半透明表面可能仍包含颅底、牙齿或金属伪影。
3. **血肿候选** 使用原始值 44 至 105 的粗筛范围，结合骨环内部区域、边缘距离、多层连续性及高密度核心，限制到单一连通区。仅在存在足够明确的候选时生成红色独立草稿。没有明确候选或存在相近的多个候选时暂停该目标。小灶、贴骨区域或低密度结构可能漏掉，钙化和伪影可能误入。这里的阈值与几何条件为测试参数，不能用于排除出血或直接确定诊断。
4. **Segment Statistics** 计算各草稿的体素数和掩膜体积，再按源网格间距独立核算。检查三个切面和三维表面，必要时用原生 Segment Editor 手工修正。**撤销草稿** 每次移除最近一个未被手改的专用图层。手动修改或更换数据后请开始新会话。双目标与自由画笔使用各自的会话，避免写错图层。

### 语言

齿轮 → **Reply language / 回复语言** 提供跟随提问语言、简体中文和 English。选择后自动保存，从下一次发送开始生效。中文选项在普通对话、处理角色和 Computer Use 的系统提示中加入“尽量使用中文回答”，并切换设置面板与常用操作按钮的文字。原生 Slicer 的语言保持不变。

### 验证记录

下表为同一句话通过 `deepseek-flash` 进行的两次实测。参数和自动定位规则由本地模块实现，模型负责观察、调用和复核。样例没有本次测试可用的人工参考分割，数值只描述实际生成的草稿。

| 公开样例 | 颅骨草稿 | 血肿候选 |
| --- | --- | --- |
| ICH-ADAPT2 | 501,734 体素，551.221 mL | 42,031 体素，46.177 mL，9 层 |
| CT-MR Brain 的 CT | 1,210,558 体素，565.027 mL | 未形成明确候选，仅创建颅骨 |

ICH-ADAPT2 的两个掩膜重叠为零。两份源 CT 均已逐体素检查。另在已知形状的合成体模上测试了两个掩膜、双候选拒绝和手改保护。体模结果不能替代真实影像上的准确度评价。

## 用公开 CT 试用

在已准备好 `.venv` 和样例的 macOS 源码目录中，双击 `SlicerAgent-CT.command`。也可以运行 `.venv/bin/python scripts/slicer_preview.py --ct`。启动器打开独立的 Slicer 进程，跳过已有的启动脚本和用户设置，使用独立端口与 `~/.sliceragent-local-preview` 下的配置、凭据和工作区。省略 `--ct` 可从空场景开始。启动器和测试仅随源码提供。

1. 找到 **SlicerAgent** 模块。第一次运行时用齿轮配置 **DeepSeek Official** 的 `deepseek-flash`，打开视觉输入，如需逐项确认，选择 **Manual approval**。用设置里的凭据输入框，不要把密钥写进对话或项目文件。
2. 确保 **Red** 可见且背景是目标 CT。如果自行加载，可从 Welcome → Download Sample Data → **CT-MR Brain** 选择样例，再将 CT 设为背景，检查前景叠加。预览启动器只加载该样例的 `CT-brain.nrrd`，初始窗宽 1800、窗位 400。
3. 直接发送下方测试指令。首次共享视图时确认所选模型。检查每张批准卡片。橙色标记表示拟选的点、轮廓或笔画中心线，半径以毫米为单位，完整参数在技术详情里。
4. 在 **SlicerAgent preview** 分割的 **Draft** 中复核结果。顶栏的 **撤销草稿** 箭头可本地撤销最近四步掩膜编辑，无需向模型发送新消息。撤销不改变窗位、布局、相机，也不删除空草稿节点。停止会话后保留场景中的草稿，丢弃本会话的撤销记录。

可复制以下指令测试自主调阈值。

> 请看 Red 视图，在颅骨样高亮环带、边缘和中央分别取样。根据读到的原始值，自己试两组阈值。每次都比较切片叠加和体素数，留下环带较连续、其他区域覆盖较少的一组。显示三维表面并看图复核。不要保存，也不要作医学判断。

可以继续测试用图像坐标选择连通区。

> 请再次看 Red 叠加，在青绿色环带上选一点，只保留该点所在的三维连通区。若未命中就重新看图，最多换点两次。把草稿三维不透明度设为 0.85，检查 3D 视图，报告实际变化。

## 设计和边界

参考 [DeepSeek Harness 的 Computer Use 源码](https://github.com/deepseek-ai/deepseek-harness/tree/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/computer-use) 中的单一执行端、会话授权、截图绑定和相对坐标设计。实现直接使用 Slicer 的 VTK、MRML 和 PythonQt 接口，无需桌面辅助功能权限。当前支持下表中的操作，尚未覆盖任意 Qt 控件、跨模块点击、操作录制或 Protocol 生成。

| 工具 | 作用 |
| --- | --- |
| `slicer_manual` | 只读内置手册，可按需取合成数据示意图。 |
| `slicer_case` | 只读教材章节、组合流程或指定教学图。 |
| `slicer_observe` | 查看可见的 Red、Green、Yellow 或首个 3D 视图。使用上一帧和 1 至 8 个点可读背景原始值与局部 5×5×5 体素范围。 |
| `slicer_view` | 滚动切片、缩放、窗宽窗位、四视图或单视图布局、三维旋转、显示或隐藏草稿表面。 |
| `slicer_edit` | 全卷闭区间阈值、单层圆形画笔、3 至 96 点的闭合多边形填充或擦除、保留选点所在的三维六邻接连通区、撤销。 |
| `slicer_batch` | 在同一个观察帧上合并多步编辑，可在末尾生成表面，默认返回新视图。 |
| `slicer_grow` | 目标和背景涂画，原生生长预览、补笔、丢弃或应用。 |
| `slicer_module` | 选择 Volumes、SegmentEditor 和 SegmentStatistics 执行头颅 CT 专用操作。 |

- 面板沿用当前角色的权限和对话记录。独立测试程序仍可指定只开放视图、草稿和内置参考资料的受限工具集。
- 每次动作使用最新视图的一次性标识。坐标从左上角开始，整幅视口按 0–999 归一化，经 VTK 像素、XY→RAS、RAS→IJK 落到源图像。布局、图像、几何或草稿变化会拒绝旧操作。遇到 `VIEW_CHANGED` 或 `STALE_FRAME` 请重新观察。3D 视图不支持直接定位深度。
- 草稿绑定一个背景标量体，要求零起始索引、无父变换、最多 134,217,728 个体素。每次修改后逐体素读回，手工更改草稿后停止后续写入与撤销。需要继续时先人工检查，再开新会话创建新草稿。
- 切片内的原始取样来自背景体，不代表透明前景或彩色分割像素。阈值单位由数据决定。斜切面画笔采用沿主穿层轴的单层体素近似。阈值及连通域可包含其他高亮组织或器材。
- 只对可公开或已获准传送的数据启用视觉输入。共享授权持续到关闭视觉输入或结束会话。常见文本标注会被隐藏，视图仍可能含有面部特征、烧录文字和其他叠加。关闭共享不能收回已发出的图像。扩展中的 Computer Use 截图仅临时存在内存中，聊天记录和日志可含文本、坐标、数值及工具回执。独立测试脚本会在 `.cache` 保留公开样例的截图与测试结果。

## 源码复测

本次使用 macOS、3D Slicer 5.12.3、Python 3.11。其他安装位置可用 `SLICER_EXE` 指定 Slicer 启动程序。新检出的源码可用以下命令准备依赖与 [Slicer 官方样例](https://github.com/Slicer/Slicer/blob/main/Modules/Scripted/SampleData/SampleData.py)。加载前程序按 Slicer 记录的 SHA-256 再次核验。

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r backend/requirements.lock.txt
mkdir -p .cache
curl -fL https://github.com/Slicer/SlicerTestingData/releases/download/SHA256/6a5b6caccb76576a863beb095e3bfb910c50ca78f4c9bf043aa42f976cfa53d1 -o .cache/CT-brain.nrrd
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tests/panel_smoke.py --ct
.venv/bin/python tests/panel_smoke.py --grow
.venv/bin/python tests/panel_smoke.py --hybrid --ct
.venv/bin/python tests/flash_ct.py
```

以下检查在空白测试实例中执行。第一条核对出厂模块、CLI 字段、按钮顺序和效果名。第二条使用本地模拟模型，检查纯文字查询、按需附图、实时观察与草稿编辑。

```bash
/Applications/Slicer.app/Contents/MacOS/Slicer --testing --no-splash --ignore-slicerrc --disable-settings --python-script "$PWD/tests/slicer_manual_probe.py"
.venv/bin/python tests/panel_smoke.py --manual --ct
```

可用原始 Word 文件离线核对 88 个小节和 30 张入选插图。面板测试使用本机模拟模型检查文字查询后再请求图 2-4-17 的流程。

```bash
.venv/bin/python scripts/verify_casebook_source.py "$SLICER_BOOK_DOCX"
.venv/bin/python tests/panel_smoke.py --cases --ct
```

需要复测双目标时，下载上述公开样例。启动器会验证分发方公布的 SHA-256。以下两条带 `--live` 的命令会向 DeepSeek 官方 API 发送公开样例视图并产生费用。真实面板测试通过本地模拟模型完成。

```bash
curl -fL https://github.com/lassoan/SlicerMONAIAuto3DSeg/releases/download/TestingData/ICH-ADAPT2.nii.gz -o .cache/ICH-ADAPT2.nii.gz
.venv/bin/python tests/panel_smoke.py --ich
.venv/bin/python tests/flash_ct.py --live --dual --ich
.venv/bin/python tests/flash_ct.py --live --dual
```

两次测试结果位于 `.cache/flash-dual-ich.*` 和 `.cache/flash-dual-brain.*`。独立验证脚本可重建同参数场景，检查原始体、掩膜、重新打开后的显示层级与可编辑性。场景导出功能只在显式设定的公开样例测试里使用。

```bash
SLICER="/Applications/Slicer.app/Contents/MacOS/Slicer"
SLICER_AGENT_TEST_BUNDLE=1 "$SLICER" --testing --ignore-slicerrc --disable-settings --python-script "$PWD/tests/dual_ct_probe.py"
"$SLICER" --testing --ignore-slicerrc --disable-settings --python-script "$PWD/tests/verify_ct_bundle.py"
```

以下 4 次在线测试将合成图或公开 CT 视图发给 DeepSeek Flash，交互式读取密钥。最后一条命令离线生成 `.cache/ICH-ADAPT2-ROI-review.mrb` 并重新加载核对。独立复测可能得到不同笔画，历史数字仅适用于上表对应的运行。对照脚本只在输入文件和渲染像素与原请求相符时重建分割。

```bash
.venv/bin/python tests/flash_ct.py --live --roi
.venv/bin/python tests/flash_ct.py --live --roi --ich
.venv/bin/python tests/flash_ct.py --live --grow --ich
.venv/bin/python tests/flash_ct.py --live --grow --ich --repeat
"$SLICER" --testing --ignore-slicerrc --disable-settings --python-script "$PWD/tests/slicer_roi_review.py"
```

面板测试使用本地模拟模型，覆盖真实 Qt 交互、后端、逐步批准和撤销。默认桥接测试离线运行。以下命令调用 DeepSeek，产生 API 费用，通过终端无回显读取测试密钥。仅在独立测试场景自动批准动作。

```bash
.venv/bin/python tests/flash_ct.py --live
.venv/bin/python tests/flash_ct.py --live --tune
```

第一项给定原始阈值并测试选点。第二项只给目标，要求取样并比较两组自选阈值。两次实测都验证了原始体素未变和三维表面已启用。

| 本次 Flash 实测 | 观察结果 |
| --- | --- |
| 给定 350–4000，按图取连通区 | 首次选点未命中，重新观察后换点成功。草稿从 1,251,296 减至 1,229,148 个体素。 |
| 自主取样和调参 | 取样 8 点，先试 800–1996，再试 500–1996。模型保留第二组，草稿共 1,095,562 个体素。 |

上述为单次运行记录，模型可选择其他参数。样例没有用于本测试的血肿参考标注。测试验证操作链和数据完整性，未评估血肿或颅骨分割的解剖准确度。
