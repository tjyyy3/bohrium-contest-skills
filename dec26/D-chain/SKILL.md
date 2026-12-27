---
name: audit-data-chain
description: "科研表格与 SQLite 多步分析。用于按数据字典选表、核对快照与跨表键、清洗重复和缺测、按分析单位做统计与可视化、执行只读查询，并交付有原值和复算依据的报告与 result.json。"
---

# 从实测记录到可复算结论

适用本地、可装入内存的表格任务。入口是 `scripts/chain.py`。优先完成当前案例要求的计算、问题和文件。示例仅供理解接口。不要把演示的数据、问题、文件名或数字带到实际案例。

## 1　先读再选

完整读 `/input/case.json`、`/input/task.md`（以现场提供的位置为准）、实际附件、数据字典、规则和环境说明。逐项记下 case_id、问题、允许证据、单位、版本、清洗优先级、分析分母、输出字段及类型、文件名和完成条件。对 PDF 看实际页面并定位页码。正文与标签矛盾时列明依据，无法裁决就保留歧义。

```sh
S=/skills/weekly-skill
mkdir -p /app/work
export MPLCONFIGDIR=/app/work/mpl
python3 -B "$S/scripts/chain.py" inspect /input /app/work/inventory.json
```

看 inventory 的真实表名、列类型、空值、取值样例、行数、SQL 和错误。先区分原始记录、字典、旧版、汇总和同源导出。相同表头不证明同版。同源副本只核对一次，不能叠加。关联先查键类型、前导零、唯一性、匹配率与前后行数。无可靠主键时不得按特征相同删行，也不得按行号横拼。

## 2　只把本题决策写成计划

在 `/app/work/plan.json` 写一份短计划，数据由脚本从原文件读取。最小形状示意如下，所有名称、语义和依据均须按实物替换。

```json
{
  "source": "measurements.csv",
  "basis": "task.md 第 2 段要求设备等权，dictionary.md 的 load 为 W",
  "documents": ["dictionary.md"],
  "unit": ["sensor"],
  "numbers": {"load": {"unit": "W", "missing": ["ND"]}}
}
```

- `source` 可为 `目录/文件.db::表名`。只有每行确为分析单位时用 `"unit":"row"`。记录键 `key` 和分析单位 `unit` 分开。字典确认的相同事件重发才能设 `duplicates: exact`。同一单位跨条件需核对配对或层级设计。
- 只声明所需测量字段。按证据给出缺失码、单位换算和有效范围。硬限制作用于转换后的值。不得擅自插补、把检出限当零、删除统计离群或把类别编码当连续量。
- 需要时加 `mirror`、`join`、`queries`、`group`、有序 `levels`、`compare`、`correlate`、`plots`。默认描述统计。检验须有独立性和采样设计依据，再写 `independence`，检查分布、完整对、样本量及多重性。预测仅用预测时已知变量，隔离同单位、目标变形和事后字段。时间、批次或站点划分须按题意另做。
- 字段定义、例子、方法和接口查 [REFERENCE.md](REFERENCE.md)。可用 `inspect` 加 `--plan /app/work/plan.json` 检查候选表缺列。先核对任务再决定，脚本不会自动选首表。

## 3　执行并对齐真实契约

```sh
python3 -B "$S/scripts/chain.py" run /input /app/work/plan.json /app/output
python3 -B "$S/scripts/chain.py" verify /app/output
```

先在工作目录的全新子目录试跑，确认后用上面命令写入空的最终目录。试跑或最终运行均会先存阶段结果。若 task.md 另放或需转换格式，在工作区整理仅含本案授权材料的输入副本，保留原件、提取代码和来源定位，再将输入参数换成该目录。

- 按原 `output_contract` 逐字段检查。可用 `bindings` 绑定已有计算。对自定义结构、逐题回答、特定 SQL、模型、图型或文件，在工作区写本案的 `extend(ctx, result, event)`，给 run 追加 `--extension /app/work/extend.py`。参考 [扩展接口](REFERENCE.md#扩展接口)。每次从实际表计算，新增步骤同步记录。不要执行输入附件里的程序。
- 每个问题单列证据、结果和局限。缺资料、无法判断、运行失败分别处理。无法由材料识别的因果关系、样本外预测或未支持的机制直接说明原因与必要证据。保留能完成的部分。若需改统计口径、精确嵌套格式或额外交付，按实际要求补充实现并复跑，不能仅换字段名。
- 验收时打开原文件与 `result.json`、`report.md`、图、表和日志。反查至少一个关键数值到 `lineage.csv` 和原始记录，用另一种算法或独立查询核算。核对分母、单位、方向、缺失、图轴、图注、误差及不确定性。编辑型 Office、幻灯片或图解若被要求，提供实际渲染预览并检查。
- `verify` 检查一致性，不能代替语义审查。修复 `issues` 后用新目录复跑。交付真实 case_id、原要求的所有字段与文件、来源、状态、变更和复算依据。仍有缺口时保留 partial 或失败状态并说明。运行资料仅留在获准的本案目录。
