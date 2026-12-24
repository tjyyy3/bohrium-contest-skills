# 合成示例（非官方案例）

`example_input/` 是本地人为构造的小型合成数据，仅用于演示与自检；不是官方隐藏案例，也不是任何真实研究的数据。

## 运行

在包根目录执行：

```bash
python3 -B scripts/run_cleaning.py --input examples/example_input --output /tmp/cleaning-example
```

安装到 `/skills/weekly-skill` 后：

```bash
python3 -B /skills/weekly-skill/scripts/run_cleaning.py --input /input --output /app/output
```

## 输入

- `case.json`：任务说明与输出契约；
- `measurements.csv`：7 行合成观测，含 1 个重复主键、缺失/无效标记与华氏温度；
- `data_dictionary.json`：字段类型、`sample_id` 主键、`temp_F` 源单位 °F/目标单位 °C、硬范围；
- `qc_rules.json`：缺失标记与全局规则；
- `workorder.md`：清洗要求（不插补、单位统一、审计留痕、不推算总体统计量）。

## 示意输出（本地跑出的结果，不是官方答案）

本次运行得到：`status="ok"`，`validation.passed=true`（15/15 校验通过，含逐单元格原始快照核验 36 个单元格 0 不一致与 `post_write` 严格校验），`result.files` 注册 21 个输出文件（另含 `source_snapshot/` 原始快照副本）。

- 1 张表 7 → 6 行；按主键 `sample_id` 删除重复 1 行（保留首次出现）；字段级问题 6 条；
- `temp_F` 按规则从 °F 换算为 °C（68.0→20.0、70.7→21.5 等，共 6 个值），记录 factor/offset 并通过反算校验；
- `<LOD`、空串等缺失/无效标记置空，不插补；越界/离群只标记不删除；无 `quality-gold`、无总体统计量推算；
- 主要输出：`result.json`、`report.md`、`data_quality_report.json`、`rules_effective.json`、`config.json`、`environment.json`、`snapshot_manifest.json`、`trace.jsonl`、`trace.md`、`code/*.py`、`tables/inventory.csv`、`tables/data_dictionary_effective.csv`、`tables/field_issues.csv`、`tables/dq_field_summary.csv`、`tables/cleaned_00_measurements.csv`、`tables/audit_00_measurements.csv`、`tables/duplicates_00_measurements.csv`。

数字仅对应这份合成数据。注意：清洗后的列名保留原字段名（如 `temp_F`，值为 °C），字段映射与目标单位见 `result.json` 与 `rules_effective.json`。

## 自检

```bash
python3 -B -X utf8 scripts/validate_package.py --run-example
```
