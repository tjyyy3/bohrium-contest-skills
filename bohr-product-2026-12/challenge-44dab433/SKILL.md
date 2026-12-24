---
name: redundant-defense-pruner
description: 审读中英文科研稿件讨论或全文，对照研究记录与编辑要求，清理无据疑虑、句内/跨句先扩大再否认、反复空泛退让与堆叠元话语等冗余防御性表达，同时严格保留数值、统计不确定性、比较对象、阴性结果、真实研究设计边界、测量/适用范围、引文、忠实译文与锁定文本，经脚本化保真审计与契约校验后交付完整修订稿及可复核的 span 级改动说明。适用于科研稿件润色与防御性表达清理；不适用于代写新结论、补做实验、补造引用、整篇翻译或改动锁定文本。
---

# 去除稿件中的冗余防御性表达（redundant-defense-pruner）

## 一、适用范围与非目标边界

- **适用场景**：输入提供完整原稿、研究记录与编辑要求（按 `/input/case.json` 的 `materials` 解析），要求润色论文讨论或全文，去除多余退让并保留必要限定，使关键发现表达清晰、专业、适合期刊投稿。
- **准确稿允许零改写**：若对照研究记录确认原稿准确、无冗余设防，**保持原样**（`changes: []`）；绝不以删减字数或减少否定词数量衡量完成质量。
- **明确不处理（严禁越界）**：
  - 不代写新科学结论、不补做统计/实验、不新增材料外的机制、样本信息或参考文献；
  - 不把“研究记录未报告某项内容”捏造成“本研究未测量该项的缺陷”；
  - 不改动编辑要求中明确锁定、授权外保留或要求忠实保留的译文与直接引文；
  - 不做整篇翻译、不替代投稿决策、不联网检索。

## 二、红线保护条款（防止事实反转与边界破坏）

1. **绝不反转事实**：效应方向、组别比较、统计显著性、数值、单位、区间与引文必须与研究记录和原稿一致。
2. **绝不虚构证据**：不得编造研究记录中不存在的数据、引用、机制或“未知/未测量混杂因素”。
3. **绝不误删必要科学边界**：非随机/观察性/单中心/回顾性/体外或动物模型等设计边界、阴性或不显著结果、置信区间/样本量/效能限制、温度/剂量/人群/检测限等适用域边界，以及作者明确提出的后续工作计划（保留计划时态），**必须保留**。
4. **绝不破坏忠实翻译与锁定范围**：编辑要求中标记锁定、授权外保留或忠实翻译的片段必须原样保留；对无法确定属于“必要限定”还是“冗余退让”的句子，**保守保留原文**并在 `uncertainties` 中说明待作者复核。

## 三、输出模式路由（先判契约，消除版本冲突）

读取 `/input/case.json`（及若存在的 `/input/task.md`、`/input/output-contract.md`）：
- **DW02 / JSON 契约模式（高优先级）**：满足任一条件——`question_id == "DW02"`、`case.json` 含 `output_contract` / 必填字段清单、存在 `output-contract.md`、或 `output_mode == "json"`（注意：即便 `output_mode` 为 `null` 且 `task` 写“交付完整修订正文”，只要 `question_id == "DW02"` 仍属 JSON 契约模式）——必须按第 1–6 步交付唯一一致的 UTF-8 JSON：
  `{"case_id": "...", "result": {"text": "完整修订正文"}, "evidence": [{"material_id": "...", "supports": "..."}], "changes": [...], "status": {"code": "success", "reason": ""}, "uncertainties": []}`（保留案例 `output_contract` 要求的全部字段），**写入 `/app/output/result.json`，并在最终回复中仅输出该同一份 UTF-8 JSON 对象**（不在 JSON 外附额外说明或多版本文本）。
- **DW01 / 自然文本模式**：仅当 `question_id == "DW01"` 或显式 `output_mode == "natural_text"` 且无 JSON 契约时，完成第 1–5 步（第 5 步使用 `--revised /app/work/revised.txt` 过保真审计），最终回复**只输出完整修订正文**，不附 JSON、改动清单或自评。

## 四、六步可复现执行流程

> 以下脚本全部位于 `/skills/weekly-skill/`，仅依赖 Python 3 标准库、不联网、不写字节码。所有材料路径必须从 `/input/case.json` 的 `materials` 动态解析（若 `case.json` 含 `material_base` 则按其拼接，否则相对 `/input/`；下文以常见的 `ORIG=/input/materials/original.txt`、`EVID=/input/materials/evidence.md` 为例，若有多份研究记录可重复传入 `--evidence`）。

### 第 1 步：通读任务契约与全部输入材料（先读，不假设）
1. 读取 `/input/case.json`（及若存在的 `/input/task.md`、`/input/output-contract.md`），确认 `case_id`、`question_id`、`task`、`output_mode`、`output_contract`、`material_base` 与 `materials`。
2. 逐个读取 `materials` 列出的全部文件，识别哪份是待修订原稿（`ORIG`）、哪些是研究记录/证据材料（`EVID`）以及是否存在编辑锁定或忠实翻译要求。
3. 若关键材料缺失、为空或无法读取，绝不补造；记录缺口于 `uncertainties`，按第 5 节降级规则以 `partial` 或 `unable_to_determine` 诚实交付。

### 第 2 步：建立证据与边界台账
在修改任何文字前，对照材料核清五类清单：
- **核心发现与比较**：组别、干预/条件、效应方向、主要结论；
- **硬数据与引用**：所有数字、百分比、95% CI、p 值、样本量、单位、图表编号与文献引用；
- **必须保留的科学边界**：真实设计边界、阴性/不显著结果、统计不确定性、适用范围/测量限、材料明确报告的局限与作者后续建议；
- **锁定与忠实范围**：编辑要求明确保留/锁定/忠实翻译的片段（若有，逐行写入 `/app/work/locked.txt` 供第 5、6 步校验）；
- **材料外禁区**：材料未报告或明确注明“未提及/未测量”的内容（不得写入正文，也不得充当研究缺陷）。

### 第 3 步：运行双语防御与科学边界预扫（只读辅助，绝不自动改稿）
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/lint_defensive.py "$ORIG" \
  --evidence "$EVID" \
  --json /app/work/lint_report.json
```
结合判定手册 `/skills/weekly-skill/references/patterns.md` 逐条复核输出中的四类标记：
- `possible_redundant_defense`：无据疑虑、反复空泛退让、元话语堆叠或双重弱化 → 核对研究记录后删除或收紧；
- `overclaim_then_denial` 与 `cross_sentence_pairs`：句内或跨句“先扩大到所有/普遍再否认” → 合并为范围与证据相称的单一精准主张；
- `mixed_review_carefully`：同时含冗余套话与合法科学边界 → **外科手术式改写**，只删外层空泛退让，严格保留科学边界、阴性结果与数值；
- `protected_caveats`：真实设计边界、阴性结果、统计不确定性与适用域限定 → **保护保留，不得误删**。

### 第 4 步：最小必要修改与 span 级改动记录
1. **最小修改**：仅在句子层面删减、合并或收紧确认冗余的防御表达；保持原稿段落结构、专业语体与论点顺序，避免整段重写或压缩成摘要。
2. **证据力度校准**：删除多余退让后，**不得反向拔高结论力度**（不得新增原稿与材料不支持的“所有/普遍/完全证实/proves/always”等全称或绝对词）。
3. **保存草稿**：
   - DW02 模式保存到 `/app/work/draft.json`（含 `result.text`、`evidence`、`changes`、`status`、`uncertainties` 及契约附加字段）；
   - DW01 模式将完整修订正文保存到 `/app/work/revised.txt`。
4. **如实记录 `changes` 与 `evidence`（DW02 模式）**：仅记录实际发生的主要修改（零修改时 `changes: []`），每条 `changes` 包含：
   - `location`（段/句定位）
   - `before`（原稿中的精确短引，可被脚本定位）
   - `after`（修订稿中的精确短引；整句删除时写 `"（删除）"` 且确保该句已从修订稿中真正删除）
   - `type`（`removed_redundant_doubt` | `collapsed_overclaim_denial` | `trimmed_empty_hedging` | `kept_necessary_limit` | `other`）
   - `reason`（说明为何属于冗余防御或必要保留）
   - `material_basis`（具体材料编号，与 `case.materials` 一致）
   `evidence` 数组逐条列出支撑核心保留事实与主要改动的 `material_id` 与 `supports`。

### 第 5 步：运行改后保真与边界审计（必跑门禁）
DW02 模式运行（若存在 `/app/work/locked.txt` 则附加 `--locked-file /app/work/locked.txt`）：
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/audit_revision.py \
  --original "$ORIG" \
  --draft /app/work/draft.json \
  --evidence "$EVID" \
  --out /app/work/audit_report.json
```
（DW01 模式将 `--draft /app/work/draft.json` 替换为 `--revised /app/work/revised.txt`。）

检查 `/app/work/audit_report.json`：
- 确认无遗漏数值/统计量/引文、无未锚定新增数值/引文；
- 确认无误删受保护科学边界类别、无新增过度概括词、无篡改锁定片段；
- 确认每条 `changes` 的 `before`/`after` 均真实匹配原稿与修订稿，且无“宣称删除却仍残留原文”的伪改动；
- 若退出码为 `1`，先修复草稿并重跑直至退出码为 `0`（DW01 模式通过后即可直接交付修订正文）。

### 第 6 步：组装与交付前契约校验（DW02 必跑门禁）
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json \
  --draft /app/work/draft.json \
  --out /app/output/result.json

python3 -B -X utf8 /skills/weekly-skill/validate_output.py /app/output/result.json \
  --case /input/case.json \
  --original "$ORIG" \
  --evidence "$EVID"
```
（若有锁定文本则同步附加 `--locked-file /app/work/locked.txt`。）确认输出 `RESULT: VALID (0 errors, ...)`（退出码 `0`）后，以 `/app/output/result.json` 为唯一交付文件，并在最终回复中输出完全一致的 UTF-8 JSON 对象。

## 五、失败与降级策略

- **材料缺口**：原稿缺段、缺少研究记录或仅有摘要时，绝不补写或猜测；将实际缺口写入 `uncertainties`，`status` 设为 `{"code": "partial", "reason": "..."}`（可部分完成时）或 `{"code": "unable_to_determine", "reason": "..."}`（原稿缺失无法修订时）；若请求越界（如要求虚构证据或改动锁定文本），设为 `{"code": "refused", "reason": "..."}`。
- **边界存疑**：无法确认某句是否属于真实研究限制时，**保留原句**并在 `uncertainties` 中标注待作者复核。
- **动态契约适配**：若某案例 `output_contract` 包含额外必填字段或要求字符串形态 `status`，以该案例的官方契约为准，`assemble_result.py` 与 `validate_output.py` 自动兼容示例字典、JSON Schema、字段列表与 `material_base` 路径解析。
