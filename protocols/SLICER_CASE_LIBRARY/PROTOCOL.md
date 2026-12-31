---
name: SlicerAgent 病例库
description: >
  用于从已加载头颅 CT 重建颅骨或血肿候选，以及主动要求保存病例、选存重建、追加版本、查找、加载历史病例。
  Save or reopen a local MRB revision with the SlicerAgent case tools.
version: 1.2.0
type: supplement
---

# 本机病例保存与加载

## 适用范围

处理“把当前场景存成病例”“只保存选中的结果”“找回上一次保存的病例”。查看 Slicer 教学案例使用 SLICER_CASES。单项文件导出沿用原来的流程。

## 输入契约

使用当前场景令牌、节点 ID、病例标识和版本标识。以查询返回的标识为准。以下示例中的变量均来自前一步工具结果。

## 工作流

内置 Skill 位于 `code_templates/slicer-case-library/SKILL.md`，随 Agent 提示加载。

- “保存当前场景为 H07”。调用 `slicer_case_library(action="scene")`，再调用 `slicer_case_save(scene=scene, title="H07")`。
- “只把 003 和分割存入 H07 新版本”。用 `slicer_case_library(action="list", query="H07")` 确定病例。重新读取 scene，核对节点后调用 `slicer_case_save(scene=scene, case_id=case_id, ids=[volume_id, segmentation_id])`。
- “加载 H07 第二版”。查找 H07，取目标病例 version 等于 2 的 revision。用 `slicer_case_library(action="inspect", revision=revision)` 核对，再调用 `slicer_case_load(revision=revision)`。

头颅 CT 的文字模式可以直接使用当前场景的原生重建工具。以原图节点、场景令牌和明确请求的结构限定范围。只在医生要求保存时归档。重建后重新检查场景及原图引用，再保存指定范围。

## 输出契约

保存后报告名称、版本和范围。每次保存独立生成一个 MRB，新版本只含这次保存的内容。加载后报告导入的内容和数量。接着处理时使用新节点 ID。

## 质量控制

检查是否同名、是否混入其他病例、必要变换是否一并保存。需要参考 CT 时核对已选 ID。历史查询不会改变场景。

## 失败边界

节点有变化时刷新。文件缺失、校验失败或身份不明时停止本次操作。超时先查状态，避免重试产生重复版本或副本。

## 隐私边界

病例元数据可能进入模型上下文，按请求限定查询范围。病例保存在本地。病例工具不返回影像、缩略图或归档路径。

## 测试契约

运行 `tests/case_library_smoke.py` 验证完整与选存场景的独立恢复。用 `tests/panel_smoke.py --library` 核对 Agent 工具、审批、界面记录和导入数据。
