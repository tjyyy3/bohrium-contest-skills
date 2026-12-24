---
name: redundant-defense-pruner
description: 审读中英文科研稿件讨论或全文，对照研究记录与编辑要求，清理无据疑虑、句内/跨句先扩大再否认、反复空泛退让与堆叠元话语等冗余防御性表达，同时严格保留数值、统计不确定性、比较对象、阴性结果、真实研究设计边界、测量/适用范围、引文、忠实译文与锁定文本，经脚本化保真审计与契约校验后交付完整修订稿及可复核的 span 级改动说明。适用于科研稿件润色与防御性表达清理；不适用于代写新结论、补做实验、补造引用、整篇翻译或改动锁定文本。
---

# 去除稿件中的冗余防御性表达（redundant-defense-pruner）

## 一、适用范围与非目标边界

- **适用场景**：输入提供完整原稿（如 `original.txt`）、研究记录（如 `evidence.md`）与编辑要求，要求润色论文讨论或全文，使论证更直接、清晰、适合期刊投稿。
- **零改写允许**：若对照研究记录确认原稿表达准确、无冗余设防，**保持原样**（`changes: []`）；不以删减字数或否定词减少量衡量质量。
- **明确不处理（严禁越界）**：
  - 不代写新科学结论、不补做统计/实验、不新增材料外的机制、样本信息或参考文献；
  - 不把“材料未报告某项内容”捏造成“本研究未测量该项的缺陷”；
  - 不改动编辑要求中明确锁定、授权外保留或要求忠实保留的译文/引文；
  - 不做整篇翻译或投稿决策。

## 二、红线保护条款（避免事实与边界破坏）

1. **绝不反转事实**：效应方向、组别比较、统计显著性、数值、单位、区间与引文必须与原材料一致。
2. **绝不虚构证据**：不得编造研究记录中不存在的数据、引用、机制或“未测量混杂因素”。
3. **绝不误删必要科学边界**：非随机/观察性/单中心/回顾性/体外或动物模型等设计边界、阴性/不显著结果、置信区间/样本量/效能限制、温度/剂量/人群/检测限等适用域边界，以及作者明确提出的后续工作计划，**必须保留**。
4. **绝不破坏锁定或忠实范围**：编辑要求中标记保留/锁定/忠实翻译的片段原样保留；遇无法判断是“必要限定”还是“冗余退让”的句子时，**保守保留原文**并在 `uncertainties` 或说明中标注待核。

## 三、输出模式路由（先判契约，防误判）

读取 `/input/case.json`（及若存在的 `/input/task.md`、`/input/output-contract.md`）：
- **DW02 / JSON 契约模式（高优先级）**：只要满足以下任一条件——`question_id == "DW02"`、`case.json` 含 `output_contract` / 必填字段清单、存在 `output-contract.md`、或 `output_mode == "json"`（注意：即便 `output_mode` 为 `null` 且 `task` 写“交付完整修订正文”，只要 `question_id == "DW02"` 仍属 JSON 契约模式）——必须输出符合契约的 UTF-8 JSON：
  `{"case_id": "...", "result": {"text": "完整修订正文"}, "evidence": [{"material_id": "...", "supports": "..."}], "changes": [...], "status": {"code": "success", "reason": ""}, "uncertainties": []}`（并保留官方 `output_contract` 要求的全部附加字段），**写入 `/app/output/result.json` 并在最终响应中给出唯一一致的最终版本**。
- **DW01 / 自然文本模式**：仅当 `question_id == "DW01"` 或显式 `output_mode == "natural_text"` 且无 JSON 契约时，最终响应只输出完整修订正文，不附改动表或自评。

## 四、六步可复现执行流程

> 下述脚本位于本 Skill 目录（评测环境中为 `/skills/weekly-skill/`）；请按实际路径调用，全部仅依赖 Python 标准库，不联网。

### 第 1 步：通读输入与编辑约束（先读，不假设）
1. 读取 `/input/case.json`、`task.md`（若存在），确认 `case_id`、`question_id`、`task`、`output_mode`、`materials` 及输出契约。
2. 逐个读取 `materials` 列出的全部文件（相对 `/input/` 解析，如 `/input/materials/evidence.md`、`/input/materials/original.txt`）。
3. 若任何材料缺失、为空或无法读取，绝不补造；记录缺口于 `uncertainties`，按第 6 步以 `partial` 或 `unable_to_determine` 诚实交付。

### 第 2 步：建立证据与边界台账
在修改任何文字前，对照材料梳理五类清单：
- **核心发现与比较**：组别、干预/条件、方向、主要结论；
- **硬数据与引用**：所有数字、百分比、95% CI、p 值、样本量、单位、图表编号与文献引用；
- **必须保留的科学边界**：真实设计边界、阴性结果、统计不确定性、适用范围/测量限、材料报告的真实局限与作者后续建议；
- **锁定与忠实范围**：编辑要求明确要求保留/不得改动的段落、忠实译文或引文；
- **材料外禁区**：材料中未报告、未证实的内容（不得写入正文，也不得作为“研究缺陷”）。

### 第 3 步：运行双语防御与科学边界预扫（辅助，不自动改稿）
```bash
python3 -B /skills/weekly-skill/scripts/lint_defensive.py /input/materials/original.txt \
  --evidence /input/materials/evidence.md \
  --json /app/work/lint_report.json
```
逐条复核输出中的四类标记（完整判定标准与中英改写示范见 `references/patterns.md`）：
- `possible_redundant_defense`：无据疑虑、空泛退让、元话语堆叠或双重弱化 → 核对研究记录后删除或收紧；
- `overclaim_then_denial` 与 `cross_sentence_pairs`：句内或跨句“先扩大到所有/普遍再否认” → 合并为范围与证据相称的单一精准主张；
- `mixed_review_carefully`：同时包含冗余套话与合法科学边界 → **外科手术式改写**，仅删外层空泛退让，严格保留科学边界与数值；
- `protected_caveats`：真实设计边界、阴性结果、统计不确定性与适用域限定 → **保护保留，不得误删**。

### 第 4 步：最小必要修改与 span 级改动记录
1. **最小修改**：仅在句子层面删减、合并或收紧明确的冗余防御；保留原稿结构与专业语体，避免整段重写或摘要化。
2. **证据力度校准**：去掉多余退让后，**不得反向拔高结论力度**（不得新增“所有/普遍/证实/proves/always”等原稿与材料不支持的全称词）。
3. **如实记录改动**：仅记录实际发生的修改，保存到 `/app/work/draft.json`。每条 `changes` 含：
   - `location`（段/句位置）
   - `before`（原稿中的精确短引，可被脚本定位）
   - `after`（修订稿中的精确短引，整句删除时写 `"（删除）"`）
   - `type`（`removed_redundant_doubt` | `collapsed_overclaim_denial` | `trimmed_empty_hedging` | `kept_necessary_limit` | `other`）
   - `reason`（说明为何属于冗余防御或必要保留）
   - `material_basis`（具体材料编号，如 `evidence.md` / `original.txt`）
4. `evidence` 数组逐条列出支撑核心保留内容与改动的 `material_id` 与 `supports`。

### 第 5 步：运行改后保真与边界审计（必跑门禁）
```bash
python3 -B /skills/weekly-skill/scripts/audit_revision.py \
  --original /input/materials/original.txt \
  --draft /app/work/draft.json \
  --evidence /input/materials/evidence.md \
  --out /app/work/audit_report.json
```
（若编辑要求指定了锁定原文，可附加 `--locked-file /app/work/locked.txt`。）
检查 `audit_report.json`：
- 确认无遗漏数字/统计量/引文、无未锚定新增数字/引文；
- 确认无误删受保护的科学边界类别、无新增过度概括词；
- 确认每条 `changes` 的 `before`/`after` 均真实匹配原文与修订稿；
- 若退出码为 `1`，先修正 `/app/work/draft.json` 并重跑直至退出码为 `0`。

### 第 6 步：组装与交付前契约校验
```bash
python3 -B /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json \
  --draft /app/work/draft.json \
  --out /app/output/result.json

python3 -B /skills/weekly-skill/validate_output.py /app/output/result.json \
  --case /input/case.json \
  --original /input/materials/original.txt \
  --evidence /input/materials/evidence.md
```
确认校验输出 `RESULT: VALID (0 errors, ...)`（退出码 `0`）后，交付 `/app/output/result.json`（DW02 模式下同步在最终回复输出同一份合法 JSON，避免出现相互冲突的多版本）。

## 五、失败与降级策略

- **材料缺口**：原稿缺段、缺少 `evidence.md` 或仅有摘要时，绝不补写或猜测；将实际缺口写入 `uncertainties`，`status` 设为 `{"code": "partial", "reason": "..."}` 或 `{"code": "unable_to_determine", "reason": "..."}`。
- **边界存疑**：无法确认某句是否属于真实研究限制时，**保留原句**并在 `uncertainties` 中标注待作者复核。
- **契约差异**：若某案例 `output_contract` 包含额外字段或要求字符串形态 `status`，以该案例的官方 `output_contract` 为准，`assemble_result.py` 与 `validate_output.py` 均自动兼容常见契约形态。
