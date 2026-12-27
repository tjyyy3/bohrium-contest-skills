# 表格清洗与逐格核对 · D-clean

同一个编号出现两次，可能是改了单位的再次导出，也可能是另一批平行测量。这个工具先按字典统一可比较的字段，再按工单决定哪些记录能合并。任一结果都能回到原始文件、物理行和列。

适用于已发表汇总表的转录、同粒度设备导出、分层指标长表及多测量列宽表。输入为本地 CSV/TSV 和显式 JSON 规则。无需联网、数据库或模型。原始文件只读。

## 一条命令看差别

下载本目录，保持相对路径。在本目录运行，指定一个尚不存在的兄弟目录。使用 Python 3.10 或更高版本，无需安装第三方包。Windows 也可把 python 换成 py -3。

~~~sh
python -B scripts/demo.py ../dclean-demo
~~~

[合成工单](example/task.md) 和 [规则字典](example/rules.json) 对应 [设备甲](example/alpha.csv) 与 [设备乙](example/beta.tsv)。演示只改变去重策略，每组都真实生成文件、核验快照并从 CSV 用 Decimal 独立复加。打开 ../dclean-demo/comparison.json 和 first_equal/cleaned.csv。

**合成示例输出**。Cu 列的和只核对变更，包含保留的异常高值。无总体推断意义。

| 策略 | 保留行 | 有数字的 Cu 行 | 统一为 mg/L 后的列和 | 冲突成员保留数 |
|---|---:|---:|---:|---:|
| flag 全部标记保留 | 18 | 9 | 31.5 | 2 |
| first 按键取首条 | 16 | 7 | 29.7 | 1 |
| first_equal 仅合并等值组 | 17 | 8 | 31 | 2 |

按本例工单使用第三组。s1:1 的 500 µg/L 与 s2:1 的 0.500 mg/L 等值，后者可在 excluded.csv 找到。s1:10 与 s2:2 的 1.20 和 1.3 不相等，两条都留。s1:7 的 25 超过范围，仍保留。筛选 Cu 且 value__qc 等于 ok 时列和降至 6，差额正好为 25。两条相冲突的数值仍在其中，不宜直接当成独立观测。

## 处理一次真实输入

1. 先读工单、字典、单位表和案例约定。检查原件，明确一行代表什么、主键是否含分层和重复序号、空白与特殊码的含义、转换方向、范围单位及保留政策。用 inspect 预览指定表的前三行和行数。
2. 按下节写规则，将命令中的 example 换为数据目录，将 example/rules.json 换为实际规则。结果目录必须新建或为空，且在输入树之外。
3. 对照下文检查冲突、标记和数量。用 verify 重算。存在案例 JSON 时再用 check 核对最终入口。修订规则后换新结果目录。

~~~sh
python -B scripts/clean.py inspect example alpha.csv beta.tsv
python -B scripts/clean.py run example example/rules.json ../dclean-one
python -B ../dclean-one/code/clean.py verify ../dclean-one
python -B scripts/clean.py check example/case.json ../dclean-one/result.json
python -B scripts/clean.py explain ../dclean-one s1:1 读数
python -B scripts/clean.py explain ../dclean-one s1:10 value
~~~

最后两条按 __source 和列名回查。支持规范列名或该表的原始列名。第一条显示因子 1/1000、原始 500、清洗值 0.5 和等值组。第二条显示两条冲突记录及其原始行列。用 s2:8 value 可核对行内 mg/L 与单位列 g/L 的矛盾，程序把数值留空并保留两处证据。

最小配置如下。假设本地 readings.csv 有 sample、mass_mg 两列，字典明确质量以 mg 给出。编号始终按文本读取。没有可靠主键时省略 key，不会自动删除行。用自己的数据时不要沿用这个示例标识。

~~~json
{
  "case_id": "mass-demo",
  "tables": [{"file": "readings.csv"}],
  "key": ["sample"],
  "measures": {"mass_mg": {"from": "mg", "target": "mg", "min": "0"}}
}
~~~

## Rules

规则文件本身可作数据字典模板。[示例](example/rules.json) 展示按行中指标选规则。宽表直接为每个测量列写一段规则。数值参数建议用十进制字符串，比例也可写成分数。所有字段名按大小写精确匹配，先重命名再引用。

| 顶层选项 | 含义和边界 |
|---|---|
| tables | 有序数组。file 是输入目录内相对路径。可给 rename 对象映射原表头，encoding 默认 utf-8-sig，delimiter 默认逗号，.tsv 默认制表符。skip 为跳过的前置 CSV 记录数。defaults 按测量列提供该表有据可查的默认单位。 |
| case_id、evidence | 默认读取输入目录的 case.json 及 task.md。无案例文件时给出 case_id。evidence 列出额外字典、工单等相对路径，只放有权使用的所需材料。 |
| key、required | 两者都要求每张表有这些列。缺失或无效键不参与分组。required 指定的值缺失时提醒复核。结构性缺列和单元格空白分开计数。 |
| normalize | 按列给空格分隔的步骤，按顺序执行。strip 去首尾空白，space 合并空白，nfkc 兼容归一，minus 替换数学负号。upper、lower、casefold 仅供文本列。兼容归一可能改变上标或编号，仅在字典授权时使用。 |
| maps、allowed、missing | 文本列分别配置精确别名表、允许字符串数组和缺失码到原因的映射。空白默认缺失。非法类别保留并标记。禁止用映射填补缺失。未指定转换的非空列保留原文。 |
| dates | 每列指定 format，例如 %Y-%m-%d。必须有完整年月日。date_only 为 true 时只输出日期，utc 为 true 时须有 %z 偏移。失败保留原文。 |
| duplicates、near | 默认 flag。first_exact 仅在组内原字段名、原值和解析的源单位全部相同时去重。first_equal 在同键组所有比较字段一致时保留首条。first 仅用于工单明确指定的首条政策，可能排除冲突成员。顺序按输入表和原始记录，先处理明确范围排除。near 为 true 另列忽略大小写和空白差异的候选组，只核对。 |
| ignore_compare | 仅列出工单明确可忽略的导出元数据，如导出流水号。不要忽略实验条件。比较时使用精确值而非四舍五入后的显示数字，缺失和无效值也比较原文与原因。 |
| measures、basis | 前者按列设数值规则。后者按列记录依据，如字典页码、表号和工单条款，会写入逐格清单。每个指标可覆盖 basis。 |
| bind | 仅当含义和类型完全一致，用新字段名映射到已有结果字段名。例如把 evidence_files 映射到 sources。复杂合约另写可复算适配脚本。 |

### 数值规则

- 默认按无单位数解析。target 为目标单位，其本身恒等。units 按源单位给乘数或 [乘数, 偏移]，即目标值等于原数乘系数再加偏移。首选行内单位，其次 unit_column、表级 defaults、规则 from。行内和列中同时有单位时，只有相同或显式换算等价才可使用。单位缺失或未知时数值留空。unit_column 供单个测量列使用，数值成功输出时同步写入目标单位。
- 混合指标用 by 指定指标列，用 rules 对象按标签选专用规则。专用项覆盖公共项，missing、censored、invalid 分别合并。逐指标核对键覆盖及单位，不认识的指标会标为 invalid。字典在外部表时先检查键唯一，按标签构造对象，勿按行号配对。
- missing 把精确标记映射到原因，如 -999 对应 not_measured。censored 可单独列出 BLQ 等删失码。invalid 可将已知故障码映射到单独的原因，三种标记不能重叠。识别带比较符的数值、LOD、LOQ，限值文本见 ledger.csv 的 bound。删失限值不会当作实测数，未知编码不猜。没有显式声明的 -999 仍按数字处理。
- decimal 默认小数点，可改为逗号。thousands 可指定逗号、点、撇号或空格。支持科学计数法。保留原始精度和单位文本，精确分数见 exact。无法用有限十进制写出时要求确认。只有给出 places 才按指定小数位就近舍入，中点取偶数。输出数字不补尾零，有效位请查原文。
- min、max 是含端点的目标单位范围，也可给 allowed_values。以舍入前精确值判断。on_range 默认 flag 保留并标记。工单明确要求时用 blank 留空或 exclude 隔离整行。没有字典依据时不要设阈值或自动删除极值。

### 案例另附指标字典时

以下是适配片段，放在工作目录使用，按本案改文件名和表头。假设 input/rules.csv 每个 indicator 只有一条乘法换算规则，input/published.tsv 的 quantity 指定指标。先确认上下界采用目标单位。多源单位、空界限或带偏移的规则要按实际字典另行构造。未用规则也先查明范围。

~~~python
import csv, json
from pathlib import Path
base=Path("input")
plans={}
with (base/"rules.csv").open(encoding="utf-8-sig", newline="") as fp:
    for row in csv.DictReader(fp, strict=True):
        key=row["indicator"]
        if not key or key in plans:
            raise ValueError(f"empty or repeated rule for {key!r}")
        plans[key]={"target":row["target"],"units":{row["source"]:row["factor"]},
                    "min":row["low"],"max":row["high"],"basis":"rules.csv indicator="+key}
with (base/"published.tsv").open(encoding="utf-8-sig", newline="") as fp:
    observed={r["quantity"] for r in csv.DictReader(fp,delimiter="\t",strict=True)}
if observed != set(plans):
    raise ValueError({"unmapped":sorted(observed-plans.keys()),"unused":sorted(plans.keys()-observed)})
~~~

把 plans 用作该测量列的 rules，把 by 设为 quantity，在 evidence 列出 rules.csv 并保留适配脚本。核对记录总数，避免一条测量被重复字典键扩成多条。

## 如何追查和复算

| 文件 | 主要用途 |
|---|---|
| cleaned.csv、excluded.csv | 保留和隔离两张同结构表，含 __source、__issues、每个测量的 __qc 和 __target。后者是预期量纲，空数值不代表已成功换算。 |
| ledger.csv | 一个输入单元格一行，含文件、原始列名、列号、起止物理行、原文、清洗值、状态、动作、原因、配置依据、换算和行去向。按 state 非 ok 或 changed 等于 1 筛选。 |
| rows.csv、groups.json | 行去向、问题、重复组类型、差异列、成员及保留者。s2:1 表示第 2 张表第 1 条数据记录，物理行另列，从 1 开始。 |
| report.json | fields 按输入和保留行分别统计。missing_fraction 分母为实际有此列的记录，删失和无效另计。raw_blank 衡量原始空白。changed 按字符串是否改变计数，conversions 按已输出且源目标单位名不同的测量计数。 |
| result.json | 本次结构化摘要、来源、限制、状态、输出路径和合约待办。自定义交付时先保留原核对包，再在外层按工单生成最终文件。 |
| snapshot/、rules.json、code/、manifest.json | 输入原件、实际规则、可运行源码、Python 版本与文件摘要。无随机步骤。verify 校验清单后重跑并比对生成文件。清单用于复现和检测意外改动。 |

报告中 source_tokens 按原单位汇总成功输出的数字。checksums 按列、指标及目标单位分开。standardized_before 是逐格规则生效后、排除行之前，kept_numeric 为实际保留的非空数值，kept_qc_ok 再筛测量状态 ok。三者都不自动解决同键冲突。禁止跨单位、跨统计量解读校验和。无有效数字时只报告零条和空和。

## 失败处理与使用边界

- 正常执行返回 0。needs_review 表示有待核项，partial 表示存在空表、无保留行或合约待补等情况。先看 uncertainty 和 contract_review。check 只验证能识别的字段名、case_id 及 files 内的相对文件路径。必须自行核对完整类型、原始工单和内联内容。
- 数据或规则错误返回 2，诊断写入标准错误。缺文件先按输入清单核实。表头冲突、坏引号和行宽不齐时定位原行。编码失败先确认来源，再显式给 encoding，预览可传 --encoding gb18030、--delimiter 和 --skip。禁止忽略解码错误。无写权限时换可写新目录，失败残件不当成完整交付。复算不一致时保留两版，核查代码、版本和原件。
- 仅按行拼接同粒度表。不同粒度、需要联接的关系表、图片、工作簿、PDF 或数据库需先走独立提取与核对，保存映射和失败。程序不会猜测统计分布、补齐字典、自动对齐无键数据或推断总体。小中型表在内存中处理，超长字段和超大文件要先分批验证并跨批复查键。
- 快照和日志含原文。只在获准的本地目录使用，分享前另行脱敏。导入电子表格时将标识符和原始文本显式作为文本，防止自动科学计数、日期转换或公式执行。
- 本目录为原创 v1.0，示例全合成，无外部数据或在线依赖。维护入口为 scripts/clean.py，解析与判定见 cells.py，表和键见 tables.py，复算见 report.py。修改后重跑演示并用新目录保留版本。用于核对时应记录实际 Python 版本、规则文件及原表，不以示例输出替代本案运行。
