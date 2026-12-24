---
name: methods-statistics-review-sheet
description: 对论文/科研材料做可复核的研究方法与统计审查：自动提取 PDF/DOCX/文本并建立页码-章节-段落定位索引与统计一致性预审信号，逐条输出原文位置、引句、缺陷类型、严重度、证据与修改建议，区分“未报告”与“做错”，保留动态 output_contract 字段并生成可复核 result.json 与审查单.md。适用于审稿式方法/统计质量检查；不适用于文献检索综述、全文翻译、语言润色或代写投稿决定。
---

# 研究方法与统计审查：定位、依据、校准、可复核交付

## 适用边界
- **适用**：针对给定稿件（PDF/DOCX/TXT/MD/CSV/JSON/TeX）及补充材料，逐项审查研究设计、变量定义、统计方法、样本量与效能、结果报告（并覆盖事实核验、引用支持、方法设计、统计报告、论证链、学术规范），交付结构化 `result.json` 与 `审查单.md`。
- **不适用**：文献检索与综述、全文翻译、纯语言润色、代写录用/拒稿决定。若任务超出范围，设 `status.code="refused"` 并写明原因。
- **零编造原则**：不为凑意见虚构缺陷；确实无问题的稿件设 `summary_result="pass"`、`findings=[]` 并在 `coverage` 记录已检查说明。禁止编造页码、表号、数值、引文或 `quote`。

## 标准执行流（两步命令，适配 Harbor / DeepSeek Harness）

设 Skill 目录为 `SKILL_DIR`（Harbor 环境固定为 `/skills/weekly-skill`；本地运行替换为当前 Skill 根目录）。

### 第 1 步：提取材料、建立定位索引并生成统计预审信号
```bash
python -B /skills/weekly-skill/scripts/prepare_audit.py \
  --case /input/case.json \
  --out-dir /app/work
```
该命令会自动读取 `/input/case.json`（及同目录 `task.md`）：
1. 提取全部声明材料（`.pdf` 自动按 `[PAGE k]` 分页并在低文本密度时尝试 OCR；`.docx`、`.txt`、`.md`、`.csv`、`.json`、`.tex` 均完整提取）。
2. 解析 `case.json` 中的 `output_contract`（含顶层与 `result` 内嵌字段），在 `/app/work/source_index.json` 中记录全部原文块（`material_id`、`page`、`section`、`paragraph`、`table`、`figure`、`text`）。
3. 在 `/app/work/audit_signals.json` 中输出确定性预审信号（95% CI 与点估计/p 值矛盾、GRIM 百分比整数一致性、跨节样本量与 p 值冲突、多组两两检验缺多重比较校正、仅写 `p<0.05`、观察性设计因果越界措辞、关键报告项缺失提示）。

### 第 2 步：人工/Agent 逐面审读并写 `/app/work/findings.json`，随后一键校验、组装与出单
1. 通读 `/app/work/source_corpus.txt` 与 `/app/work/source_index.json`，结合 `/app/work/audit_signals.json` 和 [references/checklist.md](references/checklist.md) 逐项核实（**预审信号仅作线索，必须回到原文上下文复核后再决定是否采纳或修正判断**）。
2. 将审查载荷写入 `/app/work/findings.json`（至少含 `findings`、`coverage`、`evidence`、`changes`、`status`、`uncertainties`、`summary_result`，并补齐 `case.json` 中 `output_contract` 要求的其他顶层或 `result` 内字段）。
3. 执行最终校验、契约组装与审查单生成：
```bash
python -B /skills/weekly-skill/scripts/finalize_review.py \
  --case /input/case.json \
  --index /app/work/source_index.json \
  --payload /app/work/findings.json \
  --out /app/output/result.json \
  --md-out /app/output/审查单.md
```
`finalize_review.py` 会依次执行 `check_findings`（引句跨材料真值核验、p 值提示、严重度与去重检查）→ `assemble_result`（动态保留全部 `output_contract` 顶层与嵌套字段及 `case_id`，绝不伪造 `evidence`）→ `validate_output`（结构与契约终审）→ 生成 `/app/output/审查单.md`。仅当 `FINALIZE: VALID` 退出码为 `0` 时方可交付。

## 审查与字段规范
1. **五核心检查面 + 六类审查面**：`coverage` 必须覆盖 `研究设计`、`变量定义`、`统计方法`、`样本量与效能`、`结果报告`（及题目/case 指定的其他审查面）。每项含 `{"facet": "...", "checked": true/false, "finding_ids": [...], "note": "..."}`。
2. **每条 finding 必填字段**：
   - `id`（唯一，如 `"F1"`）
   - `location`（对象，至少含 `section`/`paragraph`/`table`/`figure`/`page`/`material_id` 之一，且带原文 `quote` 或外层 `finding.quote`）
   - `quote`（必须逐字出自源材料；允许 PDF 连字符/全半角/空白差异，禁止改写或拼接不存在的原句）
   - `type`：`fact_error` / `insufficient_evidence` / `methodological` / `statistical` / `reporting` / `citation` / `norm` / `suggestion`
   - `severity`：`critical` / `major` / `moderate` / `minor` / `info`（必须与缺陷性质匹配，严禁把未报告一律写成 `critical`/`major`）
   - `evidence`（原文依据 + 为何构成问题；区分“未报告”与“做错”，禁止空泛套话）
   - `suggestion`（可执行的修改动作）
   - `status`：`confirmed` / `needs_review` / `unchecked`
3. **`evidence` 顶层映射**：`[{"material_id": "<真实材料ID>", "supports": "<支撑的条目与位置>"}]`；不可为空（除非整案不可读/拒绝）。
4. **异常处理**：
   - 扫描件/空白页/图表无法读取：标 `needs_review`/`unchecked`，引句可引用可读图注或 `prepare_audit.py` 生成的 `[UNREADABLE_OR_SCANNED: ...]` 标记，并在 `uncertainties` 写明页码。
   - 整案无法审查或超出适用范围：`status={"code": "unable_to_determine" | "refused", "reason": "..."}`，写明 `uncertainties` 与 `coverage`（`checked: false`），不伪造 findings。

## 独立子命令（调试或单步复核时使用）
- `python -B /skills/weekly-skill/scripts/check_findings.py --source <text> --findings <findings.json>`
- `python -B /skills/weekly-skill/scripts/assemble_result.py --case <case.json> --payload <findings.json> --out <result.json>`
- `python -B /skills/weekly-skill/validate_output.py <result.json> --case <case.json> [--index <source_index.json>]`
