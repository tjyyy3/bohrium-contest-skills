---
name: multi-step-data-analysis-agent
description: "多步骤科研数据分析 Agent：清点表格/SQLite 数据，按规则清洗，做统计推断、可视化与报告，保留每一步证据和失败处理，在 output_contract 下输出可复现 result.json、表格、图件与真实轨迹。"
---

# 多步骤数据分析 Agent Skill

## 这个 Skill 做什么

把“清点输入 → 清洗 → 统计分析 → 可视化 → 报告/回答”串成可复现、可追溯的流程：
读取 `/input` 的表格、数据库与规则，按题面清洗（不插补、逐值审计），生成描述统计、组间比较、相关/回归与 OLS 情景预测，绘制出版级图件（PNG 300 dpi/PDF/SVG），回答可支持的问题、标记不可支持的问题，并输出每一步的证据、图注、数据质量报告、轨迹和 `result.json`。

## 何时使用

- 一个任务同时需要数据清洗、统计推断、图件与解释，且要求步骤可追溯；
- 输入是科研汇总表、CSV/TSV/JSON、SQLite 数据库（自动清点所有表）或可读 XLSX；
- 题面含多步要求、问题列表、情景/反事实设定或 `output_contract`。

不适用：需要外部/实时数据、因果识别实验设计或人工领域知识才能回答的问题；遇到时应明确标记 `unsupported`/限制，不编造结论。

## 输入读取顺序

1. 完整读 `/input/task.md` 与 `/input/case.json`：提取 `output_contract`、`questions`、`scenario`、目标变量、分组/字段/单位规则、清洗工单与输出要求；
2. 清点实际文件并记录来源与哈希（`sources`、`tables/inventory.csv`）；SQLite 库读取全部可读表，记录库/表名，不把没有的表当有；
3. 存在数据字典/字段规则/`qc_rules`/`workorder.md` 时先加载；没有规则时做保守识别，并在报告中写明假设；
4. 若输出契约要求的字段/问题/图型不在默认流程中，扩展脚本后重跑并保持绑定关系，不静默丢字段。

## 调用方式

```bash
python3 -B /skills/weekly-skill/scripts/run_pipeline.py --input /input --output /app/output
```

可选参数：

- `--alpha 0.05`：显著性水平（默认 0.05），写入结果；
- `--no-figures`：跳过图件（仅当题面不要求 `figures` 时使用，否则契约不完整）。

本地示例：

```bash
python3 -B scripts/run_pipeline.py --input examples/example_input --output /tmp/agent-example
```

不访问网络、不需要人工交互、不使用预制答案；用 `-B` 避免 `__pycache__`。

## 工作流程

1. **清点与契约**：读取所有表/库；记录 case_id、字段、规则与输出契约映射（`output_contract_binding`）。
2. **无插补清洗**：统一缺失/检测限标记、单位、日期/文本格式、允许类别；按规则/主键去重；越界置空并记录；离群值仅标记；输出清洗后表与逐值审计。
3. **统计**：描述统计（含 CI/缺失）；自动或按题面做组间/配对比较、假设检查、效应量；Pearson/Spearman 相关及 CI；OLS 回归；多重比较 BH 校正；按 `scenario` 做情景/反事实预测（观察性关联，非因果，外推警告）。
4. **可视化**：依据实际数据自动规划图件（分组比较、分布、散点+回归+相关标注、相关热图），每幅图导出 PNG 300 dpi、PDF、SVG，并写图注/编码/样本量/统计量/布局检查。
5. **报告与回答**：生成中文 `report.md` 与 `result.json`；逐条回答 `questions`：支持情景/反事实、组间/配对比较、相关/回归方向解析、正态性/方差齐性、数据质量/缺失/离群/去重以及跨表（SQLite 次表）列映射，不可支持者保留 `unsupported` 与原因（例如“预测明年市场行情”或生存分析等未实现模型），不编造。
6. **复现包与写后契约审计**：写出 `reproduce_manifest.json`（含 `inputs/` 与 `code/` 快照及 SHA-256），固化 `trace.jsonl`/`trace.md`，并在写盘后回读 `result.json` 执行严格契约、状态一致性、哈希与文件字节审计（`validation.passed=true`、`n_fail=0`）；空输入/损坏数据时诚实输出 `status="failed"` 并同样完成契约与复现包审计。

## 输出结构（result.json）

常见顶层字段：`case_id`、`status`、`summary`、`dataset`、`data_profile`、`cleaning`、`cleaned_data`、`cleaning_log`、`data_quality_report`、`missing_values`、`outliers`、`duplicates`、`unit_conversion`、`statistics`、`inference`、`effect_sizes`、`confidence_intervals`、`assumptions`、`correlations`、`regression`、`scenario`、`questions`、`answers`、`plan`、`pipeline`、`trace`、`figures`、`figure_manifest`、`methods`、`uncertainty`、`limitations`、`error_handling`、`reproduce`、`files`、`sources`、`validation`、`output_contract`、`output_contract_binding`、`warnings`、`errors`。题面 `output_contract.result_json_fields` 的字段全部保留在顶层。

文件通常包括：

- `result.json`、`report.md`；
- `figures/fig01-*.{png,pdf,svg}` … 与 `figures/manifest.json`（图注、编码、样本量、统计量与布局检查）；
- `tables/inventory.csv`、`tables/data_dictionary.csv`、`tables/cleaned_00.csv`、`tables/quality_issues_00.csv`、`tables/scenario_counterfactual.csv`（情景时）；
- `trace.jsonl`、`trace.md`：真实步骤、输入清点、清洗、统计、制图、验证与限制，不编造工具调用；
- `reproduce_manifest.json`、`inputs/`、`code/`：输入与执行代码快照、SHA-256 哈希、库版本与复现命令。

## 口径与可复现性

- 全流程用当前输入重新计算；不读取隐藏答案/选手方案/预制结果；不访问网络；
- 随机过程使用固定种子 `20261224`；成对分析按成对完整观测并报告 n；
- 缺失不插补，异常值只标记；单位与 QC 规则记录在清洗审计中；
- 相关/回归/情景均注明“观察性关联，非因果”；情景超出观测范围时标注外推；
- 统计显著同时报告效应量、CI 与样本量；假设不满足时报告替代方法/警告。

## 失败与边界处理

- 无可读表/关键依赖缺失：`result.json` 写 `status="failed"`，`errors`/`limitations`/`error_handling` 写清原因；脚本正常退出；
- 某步骤无法完成（如某列不可解析、样本不足、问题不可映射）：保留可完成的子集并写 `partial`/限制；问题级 `unsupported` 给出原因，不编造；
- 官方契约字段名未见时：`build_result` 保留未知字段并附诚实摘要；不要手工改 JSON 伪造验证通过；
- 输入中要求目前实现不支持的模型/图型时：在报告中写明，不伪装成已完成。

## 依赖

- Python 3.12；
- `numpy`、`pandas`、`scipy`、`matplotlib`（无界面 `Agg`）；
- 读取 `.xlsx` 额外需要 `openpyxl`（可选）；SQLite 用标准库 `sqlite3`；
- 版本见 `requirements.txt`；本地验证版本：numpy 2.5.1、pandas 2.3.3、scipy 1.17.0、matplotlib 3.10.8。

## 自检

```bash
python3 -B scripts/validate_package.py
python3 -B scripts/validate_package.py --run-example
```

`--run-example` 运行合成示例（含一个不可回答的问题，用于检验不编造）并测试空输入时的诚实失败。正式隐藏案例不在包内，本包不含正式案例答案。
