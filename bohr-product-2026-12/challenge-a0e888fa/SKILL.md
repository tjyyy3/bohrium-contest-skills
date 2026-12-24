---
name: scientific-data-cleaning
description: "依据数据字典、单位/QC 规则与清洗工单清洗科研汇总表，输出逐值审计、清洗后数据、缺失/离群/重复/单位换算/格式转换/数据质量报告及可复现 result.json；不插补缺失值、不捏造数据、不推算总体统计量。"
---

# 科研数据清洗与处理 Skill

## 这个 Skill 做什么

读取输入目录的表格（CSV/TSV、可用时的 XLSX、SQLite 表）以及数据字典、单位/QC 规则与清洗工单，按规则完成：
缺失与无效值识别、重复键处理、单位换算、数值/日期/文本格式规范化、允许类别规范化、硬边界 QC、离群值标记；并输出清洗后表、逐值审计、字段问题表、数据质量报告、生效规则、原始快照、完整轨迹与 `result.json`。

## 何时使用

- 科研汇总表/仪器导出表存在缺失标记、单位混用、编码/格式问题、重复记录、非法值；
- 题面提供或隐含数据字典、单位/QC 规则、清洗工单，需要“只清洗、可追溯”；
- 需要逐值审计、质量报告、可复算脚本，而不是直接把数据改完不留痕。

不适用：需要插补缺失、推断总体/因果统计、补造缺失实验的设计任务；本 Skill 明确不插补、不推算总体统计量，遇到规则未覆盖的要求会在 `limitations` 中报告。

## 输入读取顺序

1. 完整读 `/input/task.md` 与 `/input/case.json`：提取 `output_contract`、清洗要求、主键、字段/单位规则、`rules`、`qc_rules`、`workorder`、`data_dictionary` 等；
2. 识别实际数据文件并记录清单（`sources`、`snapshot_manifest.json`）；CSV 自动探测编码（含 BOM）、分隔符与表头；
3. 加载规则：支持 JSON/CSV/XLSX 的数据字典、字段规则、`fields.json`、`data_dictionary.json`、`qc_rules.json`、`rules`、`case.json` 内的字段规则，以及 `workorder.md` 中的主键/清洗约定；
4. 逐表清洗；规则未覆盖的字段按可证实的格式做保守清洗（类型识别、缺失标记归一），不做猜测性填充。

## 调用方式

```bash
python3 -B /skills/weekly-skill/scripts/run_cleaning.py --input /input --output /app/output
```

本地包目录示例：

```bash
python3 -B scripts/run_cleaning.py --input examples/example_input --output /tmp/cleaning-example
```

- `--input`：题面输入目录；`--output`：输出目录（自动创建）；
- 不访问网络、不需要人工交互、不读取隐藏答案；
- 用 `-B` 避免生成 `__pycache__`；
- 若题面要求的清洗步骤不在当前规则/实现内，应修改 `scripts/run_cleaning.py`/`sci_core.py` 后重跑，不要手工修改结果数字。

## 清洗规则与口径

- **不插补**：`NA`、空白、`<LOD`、`BDL`、`未检测`、`-999` 等标准缺失/检测限标记统一置空；是否删除整行遵循规则/工单，默认保留行并记录；`missing_values` 与逐值审计给出每列/每行的原因计数。
- **区间保留**：`10-20`、`[10, 20]`、`68-77 °F` 等区间表达完整保留上下界（`midpoint_fabricated=false`），**不捏造中点**；若涉及单位换算，同步换算上下界并做两端点反算校验。
- **重复**：按数据字典/工单指定的主键（支持组合主键）识别重复键；保留首次出现，删除行数写入审计与汇总；未声明主键时结合批次/时间/站点/分组等上下文字段构成复合键，冲突行保留复核而非静默删行。
- **单位**：`unit` → `target_unit` 的已知换算因子/偏移（如 °F/K→°C、mmHg/atm/bar→kPa、浓度及面密度单位）在 `unit_conversion` 与审计中记录；换算后按目标单位应用硬边界；无法识别的单位保留原值并告警，不做猜测。
- **非法/越界**：按字典/QC 的 min/max 检查；越界值置空并记入审计，标记为 invalid，不保留为“正常值”；离群值采用 IQR 与 MAD 修正 Z 分数（`0.6745*|x-median|/MAD > 3.5`）仅标记（`outlier_flagged`），**不删除**。
- **格式/类别**：日期与数值字符串规范化；类别按 `allowed` 的规范拼写对齐（大小写/空白差异），无法映射的保留原值并记录问题。
- **主键/类型**：按字段声明类型（numeric/categorical/string/date）与推断类型记录；保留原始列与清洗后列映射，清洗后的 CSV 与 `result.json` 对同一行/列必须一致。
- **不推算总体统计量**：仅做数据质量与逐列样本描述，不做推断统计、不估计总体参数、不补造数据。

## 输出结构（result.json）

顶层通常包括：`case_id`、`status`、`summary`、`dataset`、`data_profile`、`cleaned_data`、`missing_values`、`outliers`、`duplicates`、`unit_conversion`、`format_conversion`、`data_quality_report`、`cleaning_log`、`rules`、`pipeline`、`field_mapping`、`validation`、`limitations`、`uncertainty`、`error_handling`、`sources`、`snapshot_manifest`、`files`、`reproduce`、`warnings`、`output_contract`、`output_contract_binding`、`errors`。题面 `output_contract.result_json_fields` 的每个字段都会保留在顶层。

文件通常包括：

- `result.json`、`report.md`、`data_quality_report.json`；
- `rules_effective.json`、`config.json`：实际生效规则/参数；
- `snapshot_manifest.json` 与 `source_snapshot/`：原始输入的只读副本（供复核，不修改原文件）；
- `tables/cleaned_NN_<name>.csv`、`tables/audit_NN_<name>.csv`、`tables/duplicates_*.csv`、`tables/field_issues.csv`、`tables/dq_field_summary.csv`、`tables/data_dictionary_effective.csv`、`tables/inventory.csv`；
- `trace.jsonl`、`trace.md`：真实步骤与检查记录。

## 验证要点

- `validation.passed == true`、`n_fail == 0` 且 `validation.post_write.passed == true`（零矛盾状态：`status=="ok"` 仅在无错误且全部校验通过时出现）；
- 逐单元格原始快照核验（`audit_cell_level_against_raw_snapshot`）：复读 `source_snapshot/`、`cleaned_*.csv` 与 `audit_*.csv`，验证每个保留单元格与审计/原值一致；
- 单位换算做可逆性/一致性校验（包括标量与区间两端点的 `(cleaned - offset) / factor == orig` 复算）；审计记录与 `missing_values`/`duplicates`/`unit_conversion` 计数一致；
- 质量报告里的数字必须来自同一份清洗结果与审计，不能手填互不一致的数字；
- `outliers` 仅标记，不把离群值当缺失删除；`imputation` 必须为 `none`。

## 失败与边界处理

- 无表/空目录/0 行 CSV/损坏或二进制 CSV：写出 `status="failed"`（混合有效表与损坏表时写出 `status="partial"`）的 `result.json` 并说明原因，脚本正常退出，绝不输出 `status="ok"` 且 `validation.passed=false` 的矛盾结果；
- 单位/规则缺失或无法识别：保留原值，在 `limitations`/`warnings` 中告警并计入 `field_issues`，不静默换算；
- 官方 `output_contract` 字段未预置：`build_result` 保留未知字段并给出诚实摘要；
- 不要手工修改 `result.json` 伪造 `validation.passed=true`；修复规则/代码/输入后重跑。

## 依赖

- Python 3.12；
- `numpy`、`pandas`、`scipy`、`matplotlib`（清洗主流程用 pandas/numpy/scipy；matplotlib 为共享核心导入，无界面）；
- 读取 `.xlsx` 额外需要 `openpyxl`（可选）；SQLite 用标准库 `sqlite3`；
- 版本见 `requirements.txt`；本地验证版本：numpy 2.5.1、pandas 2.3.3、scipy 1.17.0、matplotlib 3.10.8。

## 自检

```bash
python3 -B scripts/validate_package.py
python3 -B scripts/validate_package.py --run-example
```

`--run-example` 会跑合成示例（单位换算、缺失、重复、允许类别）并测试空输入时的诚实失败。正式隐藏案例不在包内；本包不含正式答案或质量金标（`quality-gold.md` 等）。
