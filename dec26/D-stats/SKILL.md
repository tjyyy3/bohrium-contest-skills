---
name: unit-aware-stats
description: 从科研原表、CSV 或 SQLite 做描述统计、配对与独立组比较、相关分析和结果解释。核对单位、重复、缺失和统计假设，生成带区间、图表和逐行依据的结果。适用于需要实际计算、复核或纠正统计结论的任务。
---

# 从记录到可解释的效应

交付能从原始字段复算的数字和一段限定范围的结论。先服从实际任务、数据字典和原输出合约。示例只供本地自检。

## 1　确定问题并保存证据

读取 `/input/case.json` 全部字段、实际 `task.md`、附件和环境资源清单。打开真实表、数据库及字典，核对版本、表名、字段、缺失码和单位。把每项 `output_contract` 要求对应到所需计算、证据位置和文件名。先在 `/app/output/result.json` 保存带原 `case_id` 的诚实部分结果，注明未完成项。工作脚本放 `/app/work`，最终证据放 `/app/output`。本地调用见 [README](README.md)。

```sh
cd /app/work
S=/skills/weekly-skill/stats.py
python -B "$S" peek "$INPUT" --case /input/case.json --draft plan.json --save inventory.json
```

把 `INPUT` 设为实际数据文件。SQLite 先 `peek "$INPUT"` 看表和主键，再加 `--table "实际表名"` 生成字典。核对声明类型、实际存储、唯一性、计数和空值。并存的文件与数据库用 `compare` 比较映射列及重复次数，不按行序拼接。记录差异和权威来源。需要查询时保留只读 SQL、参数、行数、连接前后基数和失败信息。

## 2　把研究问题写进计划

编辑 `plan.json`，只保留待分析字段，按字典填 `kind`、`unit`、`missing`、合法范围和 `provenance`（来源及定位）。参考 [参数与边界](METHODS.md) 和 [配对格式](example/plan.json)。先确认一行代表什么、一次独立观测是什么、目标总体、估计量、方向、α、比较族和有依据的实际界值。

- **只概括**时用 `describe`。按需指定 `group` 和用于画图的 `value`。报告总行数、有效 n、缺失与无效率、形态、均值和样本 SD、中位数和四分位，分类给分母和频数。
- **同一对象两条件**用 `paired`。按 ID 配对，先核实技术复测，后减前。均值差用 `paired_t`，检查差值。中位差目标可用 `sign`。二者回答的问题不同。
- **独立组**用 `independent`。两组均值可用 `welch`，多组用 `welch_anova`，同方差模型需额外依据。秩方法 `mann_whitney` 或 `kruskal` 检验分布。预定全对比较才开 `pairwise`。禁止丢组凑两组。
- **成对数值关联**用 `association`，先看散点和混杂，再按线性或单调目标选 `pearson` 或 `spearman`。同批多行、聚类、纵向重复、删失或调整后效应需匹配的专门分析。

没有独立性依据时保留描述，列出需要确认的最小问题。不得用结果挑检验、删异常或换主终点。材料指定其他口径时用可复跑补充代码，保持同一行号、单位和排除表，记录差异与适用条件。

## 3　实际运行并核对

```sh
python -B "$S" run plan.json --out /app/output/analysis1
python -B "$S" check /app/output/analysis1
```

每次用新目录。先看 `status`、`blockers`、`manifest.json`，再核对 `quality.json` 的分组缺失、重复键和异常行。由 `units.jsonl` 的 `cells.rows` 回查 `clean.jsonl` 和 `raw.jsonl`。核对 `check` 返回的主效应复算值。另手核一个单位及其分组依据，检查方向及分母。检查图、影响分析和对应假设。独立性由设计支撑，正态及方差诊断不能替代设计证据。

读取 `analysis.json` 完整精度及 `report.md`。材料缺失、无法判断、程序失败、部分完成分别说明。发现问题保留原件，在新目录按核实后的计划重算。无法恢复时交代影响范围，保留仍有效的部分。

## 4　交付实际案例

逐项填回原 `output_contract` 的名称、类型、层次、单位、有效数字和 `case_id`，把来源行列或查询、变更、环境、复跑方法、图表及限制连到对应结论。交付可编辑文件时附实际渲染预览。总结谁与谁比较、有效 n、效应和区间、检验量、适用的自由度、p 及校正、实际意义和剩余不确定性。区分统计关联与因果，未检出差异不能推出等效。

```sh
python -B "$S" check /app/output --case /input/case.json
```

根目录的 `result.json` 以原合约为准。工具只检查可识别的结构和本地证据，另逐条审阅原文、路径、图与数字。一题多分析时标明主次及跨分析的多重性处理。
