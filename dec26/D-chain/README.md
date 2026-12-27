# D-chain · 一台设备算一次，还是一条读数算一次？

同一次采样任务，记录得更勤的设备可能改变组间差异的方向。这个 Skill 从本地文件和 SQLite 取数，将原始记录、读数、分析单位和分组结果分开保存。每个组均值都能追到入算记录。出现权重敏感性时，报告和图表同时展示两种结果。

## 一分钟上手

在本目录使用 Python 3.11 或 3.12。完整演示需要 Matplotlib 和 NumPy。使用已有环境即可。若需安装，可在自己的虚拟环境中执行 `python -m pip install -r requirements.txt`。运行不访问网络，不需要数据库服务。示例目录必须是新路径。

```sh
python -B example/demo.py try-meter
python -B scripts/chain.py verify try-meter/report
```

打开 `try-meter/report/report.md` 和 `figure-01.png`，再看 `result.json`。示例脚本会在你指定的目录中生成虚构的两种运行模式、传感器原始读数、旧班次表、设备表、乱序 CSV 导出、任务说明与字典。它执行正式入口使用的同一分析函数，并用单独的 SQLite 查询复核。无需手工录入测量值。

**示例输出，仅来自自制数据。** 20 条原始记录中有 1 条重复上传，保留 19 条。1 条缺测，1 条超出字典硬上限，剩余 17 条有效读数、8 台设备。读数按设备先平均，再按组等权平均。

| 模式 | 有效读数 | 有效设备 | 设备等权均值 W | 读数均值 W |
|---|---:|---:|---:|---:|
| A | 13 | 4 | 6 | 10.153846 |
| B | 4 | 4 | 8.5 | 8.5 |
| B − A | | | +2.5 | −1.653846 |

A 组一台设备贡献了 10 次读数。图中的菱形对应设备等权均值，空心方块对应按读数计算的均值。逐台剔除后差值范围为 1.16667 到 4.5 W。这个范围衡量单台设备的影响。分配机制未知，不能把差值归因于模式本身。

## 看一次出错和恢复

```sh
python -B example/demo.py try-faults --faults
python -B scripts/chain.py inspect try-meter/input inventory.json --plan example/plan.json
python -B scripts/chain.py run try-meter/input example/plan.json try-again --extension example/extend.py
python -B scripts/chain.py verify try-again --against try-meter/report
```

`--faults` 在新目录分别执行原样重跑、两份同步换值、坏类型、重复维键、缺匹配、单边换值、错表和缺文件。每个变体有自己的 `result.json`。演示程序检查预期状态，有差异会中止。故障目录内的非成功状态是实际分析结果。对照原始版和 changed 版的图、表、摘要，确认结果随输入变化。

## 接入自己的材料

1. 在实际材料目录放入 case.json、task.md 与有权处理的数据。没有案例文件的日常分析可改在计划写 `case_id`，用 `documents` 指向本地字典和任务说明。计划和输出放在材料目录之外。
2. `python -B scripts/chain.py inspect data inventory.json` 清点所有候选表。结合字典选主表、事件键、单位与目标，按 [字段参考](REFERENCE.md) 写 `plan.json`。只写决策，脚本读实际数据。
3. `python -B scripts/chain.py run data plan.json delivery` 生成一份新交付。若有特定问题或额外格式，附加自己编写和审查的 `--extension extend.py`。示例扩展仅适用于演示班次。
4. `python -B scripts/chain.py verify delivery`，再按 `delivery/reproduce.md` 在另一目录复算。若已有交付目录，改用新目录名，原结果保持不变。

| 需要核对 | 在交付目录打开 |
|---|---|
| 当前结论、逐问证据、遗留问题 | report.md、result.json 的 summary、answers、issues、uncertainty |
| 选了哪些文件和列 | repro/input/、fields.csv、profile.json、result.json 的 sources、tables、field_map |
| 哪些记录变化了 | raw.csv、有关联时的 lookup.csv、clean.csv、changes.csv、quality |
| 分母和数值 | lineage.csv、units.csv、statistics.csv、按需生成的 contrasts.csv、correlations.csv |
| 视觉或额外计算 | figure-*.png 与同源 SVG，按需生成的 query-*.csv、predictions.csv、扩展产物 |
| 重跑与核验 | repro/plan.json、repro/code/、可选 repro/extend.py、events.jsonl、manifest.json |

`0 ok` 表示本次所声明的步骤执行完成。`2 partial` 表示部分可用，检查首个问题与具体字段。`3 blocked` 表示缺件或关键口径冲突，先修输入或规则。`4 failed` 表示读取、依赖或运行故障，检查编码、数据库和权限。verify 通过一致性检查后仍返回原分析状态码。输出位置本身不可写时只能向终端报错。

## 适用范围与维护

- 面向可放入内存的矩形表、局部只读 SQLite、等权连续测量和分组分析。默认不作显著性推断，不自动填补，不训练分类器。复杂调查权重、时间序列验证、因果估计、多层实验或不规则文档需按案补充。详见 [能力边界](REFERENCE.md#方法与边界)。
- 版本 1.0.0。代码、文档、合成数据生成器均为本作品原创。依赖来自 Python 标准库及各包公开发行版。实测环境为 Python 3.12.2、SQLite 3.43.1、NumPy 2.5.1、SciPy 1.17.0、Matplotlib 3.10.8。未在官方案例或平台模型上测试。
- 只处理获准材料。交付会复制实际来源、代码和行级数据，请在允许的目录内运行并控制共享范围。外来表格按纯文本导入，保留前导零，避免电子表格解释公式。请勿把真实交付、缓存或原始数据放进公开 Skill 目录。
- 升级规则时同步修改版本和说明，复跑演示、故障对照、独立 SQL 与同源校验。报告问题请附脱敏字段、最小输入、版本及失败阶段。Agent 入口见 [SKILL.md](SKILL.md)。
