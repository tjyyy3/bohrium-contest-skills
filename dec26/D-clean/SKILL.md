---
name: audit-table-clean
description: 按数据字典和清洗工单处理科研表格、已发表汇总表转录和设备导出。用于缺失与删失区分、单位和编码修复、异常标记、重复与跨表核对、输出可复算清洗表和字段级质量报告。
---

# 从原表到逐格清单

接到清洗、质控、单位统一或复核请求时，直接处理本案材料。只依赖 Python 3.10+ 标准库。工具适合可对齐的 CSV/TSV 长表和宽表。示例仅供学接口。

## 1 先确定一行的含义

在 /app/work 工作。先通读 /input/case.json、实际 task.md、工单、字典、逐指标单位及 QC 规则，再打开真实原表，检查编码、分隔符、表头和原始标记。记录 case_id，逐项列出 output_contract 要求的文件名、字段、类型、证据和粒度。以原件为准，不能从文件名推断数据。先用下列命令列目录，再追加真实相对表路径预览。

~~~sh
cd /app/work
python -B /skills/weekly-skill/scripts/clean.py inspect /input
~~~

判断一行是哪个表、分层、批次、指标和统计量。已发表汇总值不当作独立观测。**禁止插补缺失或无效值、倒推原始实验、推断总体统计量。** 只修有明确依据的存储或编码错误，无法判定时保留原文、位置和待确认原因。

## 2 写本案 rules.json

按 [配置说明](README.md#rules) 将字典编译为规则，逐字段附依据。不得直接套用合成示例。完整保留输入顺序，只有同粒度表才合并。下面仅展示配置形状，字段和阈值必须来自实际材料。

~~~json
{
  "tables": [{"file": "table.csv"}],
  "key": ["record", "metric"],
  "measures": {"value": {"by": "metric", "unit_column": "unit", "rules": {
    "mass": {"target": "mg", "units": {"g": "1000"}, "min": "0"}
  }}},
  "evidence": ["dictionary.md"]
}
~~~

- 编号、分类、脚注默认按文本保留。只有字典授权时才做别名和空格归一。宽表按数值列逐个配置。多个指标共用数值列时按指标分派，核对规则表键唯一及双向覆盖。
- 区分空白、未测、未检出、删失、无效、真零。异常界限按目标单位比较。缺乏依据时只标记，不裁剪极值。单位冲突不可猜。记录规则来源、精度及任何手工判断。
- 缺少可靠键就省略 key。默认只标重复。只许原文去重用 first_exact，允许换算后等值去重用 first_equal。不同平行、分层和冲突记录须单独核对。禁止仅因数值相同去重。
- 遇到不兼容的表、特殊纠错规则或额外任务，在工作目录写本案适配脚本，保留原始字节到中间表的行列映射及前后值。核验字典连接基数，避免静默丢行或扩行。无法支持的步骤单独说明。

## 3 执行、复算、交付

~~~sh
cd /app/work
python -B /skills/weekly-skill/scripts/clean.py run /input rules.json run1
python -B /skills/weekly-skill/scripts/clean.py verify run1
~~~

立即保存可用部分。回读 cleaned.csv、excluded.csv、rows.csv、ledger.csv、groups.json 和 report.json。核对输入行数等于保留加排除，逐类检查标记、单位量级、冲突成员、原行列和分母。按指标与单位从清洗表另算关键数，解释变化来自哪条规则和哪些记录。用同一脚本的 explain run1 来源编号 列名 追查同组原值和规则。校验和只用于核账。若需图表或查询，按工单交付实际文件、所用记录和方法，明确不适用的统计假设或查询失败。

将本案实际文件放到 /app/output。若默认文件及 JSON 完全符合工单，可复制 run1 的内容。否则保留核对包于 /app/output/audit/，用可复跑脚本生成约定的根目录文件并修正相对路径。逐字段编写最终 result.json，保留原 case_id、全部原 output_contract 字段及类型、真实结果、状态、来源定位、变更、未决事项与局限。不能用文件名替代要求内联的结果。附上所用适配代码和命令。

~~~sh
python -B /skills/weekly-skill/scripts/clean.py check /input/case.json /app/output/result.json
~~~

最后人工逐条复核原约定，check 只查可识别字段名、案例标识和相对文件清单。缺材料写缺件和受阻范围，证据不足写待核项，运行失败写错误、恢复动作和已产出的部分。必要时按实际合约交付部分结果。修订规则后换新目录重跑，保留原件。
