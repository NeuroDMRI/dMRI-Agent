# 编辑分割 · Segment Editor

> 从阈值、种子或手工轮廓建立分割，再做局部修整、连通域筛选和布尔运算。

<!-- match: SegmentEditor segment 分割编辑器 分割工具 图标 无字按钮 选项图标 骨重建 勾画 血肿 颅骨 编辑分割 mask 无文字按钮 没有文字的按钮 纯图标 按钮说明 工具栏 无文字图标 两列图标 -->

输入包括 Segmentation、目标 Segment、参考几何，以及需要时的 Source volume。输出一般是分段的二值掩膜。Mask volume 另生成体，Show 3D 控制表面显示。

**操作前**　核对源体、父变换、目标分段 ID、编辑范围和覆盖规则。新建专用草稿，保留原对象。换 Source volume 不会自动重建分割网格。

**定位**　调用 `availableEffectNames()`，按确切名称执行 `setActiveEffectByName(name)`，再读 `activeEffect().name`。工具名称独立于显示语言。调用前确认当前模式允许该动作。

**受限图形模式**　仅开放独立单草稿的阈值、单层画笔、擦除、点选连通区、显示和撤销，另有双目标 CT 专用操作。两种草稿不混用。下列其余工具供选法和指导接管，手册不会增加写权限。

### 双列布局中的图标顺序

| 行 | 左侧 | 右侧 |
| --- | --- | --- |
| 1 | 箭头　退出效果 None | 黑白横条　Threshold 阈值 |
| 2 | 绿色画笔　Paint | 铅笔　Draw |
| 3 | 橡皮　Erase | 白色闭环　Level tracing |
| 4 | 蓝绿散点　Grow from seeds | 蓝绿横层　Fill between slices |
| 5 | 四向箭头　Margin | 中心红叉　Hollow |
| 6 | 弧形网格　Smoothing | 红剪刀　Scissors |
| 7 | 红框小岛　Islands | 叠放方格　Logical operators |
| 8 | 脑形图　Mask volume | — |

行号只帮助人认图，布局可变。工具栏共 14 个编辑效果。箭头、Add、Remove、Show 3D、Undo 和 Redo 在这 14 个之外。

[双列图标原图](../figures/tools.png) · [阈值](../figures/threshold.png) · [点选连通区](../figures/islands.png) · [剪刀](../figures/scissors.png)

以上都是本机 5.12.3 合成数据界面。模型可用 `slicer_manual(figure="tools")` 单独看图。运行时勿照搬图上的数值、覆盖方式、坐标或节点名。

## Controls · 绑定与保护

<!-- match: 编辑范围 覆盖 修改其他段 允许重叠 masking overwrite 编辑强度范围 参考几何 specify geometry 撤销 重做 表面不显示 Show 3D 退出编辑 取消工具 小箭头 眼睛 绿箭头 -->

- **Segmentation / Source volume**　设定目标分割及强度来源。初次选体通常决定参考网格。网格范围不足时检查 Specify geometry，改变已有分割的网格可能重采样，先保存可回退副本。
- **Add / Remove**　增加或移除段。Add 后保存实际 segment ID，再核对当前选中项。Remove 会删段，暂时隐藏用眼睛。
- **Show 3D**　打开后生成或更新闭合表面。检查分段可见性、父显示节点、视图限制和非空网格。只改表面转换平滑度时，分割掩膜体积应保持不变。右侧绿箭头进入 Segmentations。
- **Masking**　Editable area 限制可改区域，Editable intensity range 限制原始强度。Modify other segments 决定是否覆盖所有段、仅覆盖可见段或允许重叠。需要保护其他段时检查 Allow overlap 及效果是否绕过掩膜。
- **Undo / Redo**　编辑历史有容量限制。Agent 自有草稿的撤销另行记录，不能默认撤回模型导出或其他模块改动。手动改动后先暂停。

## Threshold · 选择强度区间

<!-- match: 阈值 阈值分割 灰度范围 强度范围 骨阈值 灰度筛选 阈值提取 automatic threshold 黑白横条 黑白条 阈值按钮 -->

1. 选定源体与独立目标段。按原始强度设 `MinimumThreshold` 和 `MaximumThreshold`。可用局部直方图或自动阈值提出起点。
2. 先看预览。Apply 写入当前段，Use for masking 改变后续可编辑强度范围。确认用户要哪一种。原生脚本效果在绑定编辑器后可用 `effect.self().onApply()`，不能把这一方法套用到所有效果。
3. 回读掩膜，检查上下界、体素数、覆盖范围及相邻层。原始值未确认前不假设单位。全局区间混入其他区域时考虑 Islands、Grow from seeds 或局部限制。

受限模式的 `slicer_edit(action="threshold")` 按闭区间替换整个单草稿。需要保留原编辑时先停止。参考 [threshold](../figures/threshold.png)。

## Paint · 局部涂画

<!-- match: 画笔 笔刷 手绘 涂画 补画 涂抹 画种子 球形笔刷 paint 绿色画笔 画笔图标 绿色笔刷 -->

选段、半径和笔刷模式。沿切片点击或拖动，松开提交。球形笔刷可能改动邻层。原生 `BrushAbsoluteDiameter` 是直径，检查物理单位、相对尺寸和 `BrushSphere`，不与 Agent 的 `radius_mm` 混用。

有确定的空间轨迹可用已验证的物理笔刷。受限模式 `paint` 在单草稿上画圆或线段，斜面使用单层近似。复核轨迹、变更层和掩膜边界。只有模糊意图时先让用户标注范围。

## Draw · 沿闭合轮廓填充

<!-- match: 轮廓勾画 画轮廓 闭合曲线 多边形 勾边 描边 铅笔 画线闭合 闭合轮廓 -->

选择一个明确的切面，左键逐点或拖动描线。双击补最后一点并封闭，或右击封闭当前轮廓。检查自交、首尾连接与内部填充。

输入为有序且共面的点。代码栅格化替代手绘时须核实参考网格与边界规则。没有轮廓时需界面交互。只标了几层可以转 Fill between slices。

## Erase · 移除局部掩膜

<!-- match: 橡皮 橡皮擦 擦除 局部擦掉 错画 去除粘连 橡皮图标 橡皮擦图标 -->

选目标段和可编辑区域，明确单层或球形。普通擦除将笔刷覆盖区域从当前段移出。若把另一段设为编辑区域，还要检查是否发生段间转移。

可由确认过的轨迹驱动。受限模式 `erase` 只支持单草稿局部擦除。检查修改前后差异、邻层和其他段。两个目标仍粘连时不能直接认定 Islands 能分开。

## Level tracing · 沿等强度线取轮廓

<!-- match: 等值线 等灰度线 自动描边 沿边缘追踪 灰度追踪 level tracing 白色闭环 闭环图标 白色圈 -->

移动光标，在切片上查看穿过光标强度的候选轮廓。轮廓符合目标才单击应用。此处的鼠标位置决定了结果，需要确定的切面与落点。

核对闭合范围和相邻层。灰度不连续或泄漏到相邻组织时停止，可改为人工 Draw 或建议种子分割。不能把一层轮廓直接当作完整的三维掩膜。

## Grow from seeds · 多类种子分割

<!-- match: 种子生长 区域生长 从种子生长 阈值分不开 灰度相近 连在一起 前景背景 分不开 粘连 分离粘连 growcut 蓝绿散点 灰度接近 阈值不好分 目标和背景 种子法 两块相连 组织粘在一起 -->

至少给两个可见段放置代表性种子，如目标与背景。隐藏无关分段。先保留种子副本，再 Initialize、检查多切面，增加种子后 Update。必要时调整 `SeedLocalityFactor`。擦掉或撤回已有种子后宜 Cancel 并重新初始化。

使用 `slicer_grow` 时，先在最厚、最均匀、最有把握的目标内部点一下。笔刷整个落在目标内，避开尖端和可疑边缘，不要沿边界描线。对明显分开的部分再补内部点。背景点放在目标周围几侧容易被误选的相邻区域，远处的空气或骨头通常不能代表这些区域。先 `preview`，看叠加图，溢出就在溢出区域内部补背景点，漏选就在漏选区域内部补目标点。用返回帧直接 `refine` 或 `apply`。种子本身放错时重新开始。默认只保留当前层。

缺少可靠种子时请人标记。原生面板 Apply 会用结果覆盖种子段，提交前应复核边界。SlicerAgent 的工具在临时分段上运行原生效果，只将确认后的候选加入独立草稿。

## Fill between slices · 在已画层之间插值

<!-- match: 隔层画 补全中间层 稀疏轮廓 层间插值 补齐切片 插层 只画了几层 跳层 轮廓插值 补上中间 中间补上 画了几层 画了几张 隔几层 自动补齐 蓝绿横层 填补中间层 补齐中间 插值分割 -->

同一方向的若干切片已有完整分割轮廓。只显示要处理的段，备份已画层后 Initialize，在中间层检查变化。形态突然分叉处先补画关键层，再 Update、检查并 Apply。

这里依据已有形状插值，不利用源图像强度判断边界。多处断裂或突然改变拓扑时不能只验证首尾层。若意图是把体数据改成更薄的层，查 ResampleScalarVolume。

## Margin · 按毫米扩张或收缩

<!-- match: 膨胀 腐蚀 外扩 内缩 扩大一圈 收缩 边距 扩张 扩边 四向箭头 四个箭头 -->

在副本上设置有符号 `MarginSizeMm`，正数扩张，负数收缩。确认 `ApplyToAllVisibleSegments` 的范围和覆盖模式，再 Apply。

回读有效变化、体素间距、体积和是否碰到网格边缘。收缩可能消除薄结构，扩张可能使对象相连。交付空心外壳时考虑 Hollow。

## Hollow · 生成壳体

<!-- match: 空心 掏空 壳体 薄壳 做外壳 壁厚 hollow 中心红叉 中间红叉 中心红色 -->

从有体积的段生成壳体。设置 `ShellThicknessMm`，用 `ShellMode` 选择内侧 INSIDE_SURFACE、跨原边界 MEDIAL_SURFACE 或外侧 OUTSIDE_SURFACE。确认是否只改当前段。

在正交切片上检查实际厚度、断裂和外边界截断。体素分辨率会限制可表达的厚度。若只需透明观察内部，不要改变掩膜，调显示不透明度即可。

## Smoothing · 平滑掩膜和处理小孔

<!-- match: 平滑分割 平滑掩膜 开运算 闭运算 补小孔 填小洞 锯齿 表面台阶 中值平滑 去毛刺 弧形网格 平滑按钮 -->

先区分掩膜编辑、闭合表面显示和输出网格处理。只想改善显示时先看 Show 3D 转换选项。对独立网格查 SurfaceToolbox。

原生 `SmoothingMethod` 可选 MEDIAN、GAUSSIAN、MORPHOLOGICAL_OPENING、MORPHOLOGICAL_CLOSING 或 JOINT_TAUBIN。开运算可去掉细小突起，闭运算可能填小孔并连起相近区域。根据方法核对 `KernelSizeMm`、`GaussianStandardDeviationMm` 或 `JointTaubinSmoothingFactor`。

全段 Apply 和局部刷过的范围不同。联合平滑会考虑多个可见段，重叠时检查段顺序。比较体积、细桥、天然开口和相邻段。平滑后不要沿用旧统计。

## Scissors · 沿轮廓填充或剪除

<!-- match: 剪刀 剪除 剪掉 三维剪切 剪切 背板 去头托 去床板 游离块 裁剪分割 擦除内部 erase inside 红剪刀 剪子 红色剪刀 -->

1. 确认目标段、视图和被遮挡结构。`Operation` 区分 EraseInside、EraseOutside、FillInside、FillOutside。`Shape` 可选 FreeForm、Circle、Rectangle。
2. 切片视图还要检查 `SliceCutMode` 与 `SliceCutDepthMm`。在 3D 界面，投影轮廓可能影响沿视线深处的结构。先旋转确认，只有屏幕轮廓且深度不清时暂停。
3. 使用确认的轮廓，提交后检查差异包围盒、穿过的层数和另一视角。范围不符则停止，回退本人创建且未被手改的草稿。

独立游离块可先查 Islands。剪的是网格则查 DynamicModeler。当前受限模式没有自由三维剪切操作，需要接管。参考 [scissors](../figures/scissors.png)。

## Islands · 按连通区域保留、删除或拆分

<!-- match: 孤岛 孤立点 独立区域 游离块 去碎片 碎块 连通域 连通区 连通块 保留点选 保留选中 保留点击 只保留 最大块 最大岛 拆成多段 拆开小岛 去掉小块 去除噪点 keep selected island connected component 红框小岛 点中的 点到的 选中的那块 点选区域 点中这块 保留这一块 点中的那一块 最大连通域 选中连通块 只留这一块 去掉小岛 去掉碎片 -->

根据意图设置 `Operation`。先读回选中项，不能单凭 OCR 中出现某个选项就假定已选。

| 意图 | 枚举值 | 提交条件 |
| --- | --- | --- |
| 保留最大块 | `KEEP_LARGEST_ISLAND` | Apply，仅在最大块确为目标时用 |
| 去除小块 | `REMOVE_SMALL_ISLANDS` | 核对 MinimumSize 的体素数后 Apply |
| 拆为多个段 | `SPLIT_ISLANDS_TO_SEGMENTS` | 核对最小尺寸、预期段数后 Apply |
| 只留点中的块 | `KEEP_SELECTED_ISLAND` | 在切片内点击非空目标 |
| 删掉点中的块 | `REMOVE_SELECTED_ISLAND` | 在切片内点击非空待删区域 |
| 填入点中的空区 | `ADD_SELECTED_ISLAND` | 在切片内点空区，先排除连到外界的背景 |

点选模式中 Apply 灰掉是正常状态。先核对点落在当前掩膜的预期位置，提交后确认保留的是该点所属区域。多个结构已连在一起时先复核粘连处，可考虑局部修正或种子分割。

混合模式处理场景里已存在的分割时，先查 `slicer_manual(module="Segmentations", section="Detached supports")`，其中包括从现有 segment ID 读取掩膜、专用副本、原生 Islands 与逐体素复核。自有观察草稿的编辑助手适用于独立草稿。

受限模式的 `keep_component` 只在独立单草稿上使用六邻接，须明确要求。联合 CT 路径另有空间筛选，不提供同一落点操作。合成验证中，点中较小区域保留 4,139 体素，取最大块会得到另一个 20,035 体素的对象。参考 [islands](../figures/islands.png)。

## Logical operators · 对分段做集合运算

<!-- match: 布尔运算 逻辑运算 差集 交集 并集 相减 减掉 合并两个分割 合并分段 取反 subtract union intersect 叠放方格 两个方块 重叠方块 叠在一起的方格 两个正方形 -->

明确目标段 A、操作数 B 和输出。新建目标副本，再按 `ModifierSegmentID` 指定 B。减法为当前段 A 减去 B，先后顺序决定结果。

`Operation` 有 COPY、UNION、INTERSECT、SUBTRACT、INVERT、CLEAR、FILL。执行前显式检查 `BypassMasking`、参考几何及是否会覆盖其他段。反选和填满可能影响整个参考网格。

用体素集合核对，A−B 应与 B 无重叠且是 A 的子集。若编辑的是标量图像而非两个段，查 Mask volume。禁止在不明目标上试用清空。

## Mask volume · 用分段处理原始强度

<!-- match: 体遮罩 掩膜体数据 挖掉 部分置零 遮掉 用分割裁剪 按分割保留 去背景 导出二值掩膜 mask volume 脑形图 小脑图标 黑底脑 脑图标 -->

选中作为掩膜的段，绑定输入体和独立的新输出体。`Operation` 为 FILL_INSIDE、FILL_OUTSIDE 或 FILL_INSIDE_AND_OUTSIDE。前两项检查 `FillValue`，内外分别赋值时检查 `BinaryMaskFillValueInside` 和 `BinaryMaskFillValueOutside`。

若需要二值掩膜，关闭软边并验证唯一值。只替换区域外灰度时核对内外采样和 `SoftEdgeMm`。这个效果通常保留网格范围，若需要更小的输出体查 CropVolume。

---

[返回手册](../../PROTOCOL.md) · [分割对象与格式](Segmentations.md) · [分割统计](SegmentStatistics.md) · [Slicer 操作说明](https://slicer.readthedocs.io/en/v5.12.0/user_guide/modules/segmenteditor.html) · [效果参数](https://slicer.readthedocs.io/en/v5.12.0/developer_guide/modules/segmenteditor.html) · [编辑器 API](https://apidocs.slicer.org/main/classqMRMLSegmentEditorWidget.html)
