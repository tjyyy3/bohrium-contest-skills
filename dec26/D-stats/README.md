# 先数试片，再谈差异

把 CSV、TSV 或本地 SQLite 表整理成**可回查的单位表、一段带区间的结果文字和一幅图**。适合两条件配对测量、独立分组、数值关联与字段概括。支持中文列名。Agent 入口见 [SKILL.md](SKILL.md)，换数据看 [参数、公式及降级规则](METHODS.md)。

## 一条命令看效果

在本目录运行。建议 Python 3.10 以上，已有科学计算环境可直接试。需安装时在自己的隔离环境执行 `python -m pip install -r requirements.txt`。依赖来自 PyPI，SQLite 用 Python 标准库。查看表结构与比较数据源只需标准库。分析需要 NumPy 和 SciPy，图形需要 Matplotlib，可指定 `--no-plot`。本地实测 Python 3.12.2、NumPy 2.5.1、SciPy 1.17.0、Matplotlib 3.10.8、SQLite 3.43.1。其他版本未逐一验证。

```sh
python -X utf8 -B stats.py run example/plan.json --out demo
```

打开 `demo/report.md` 和 `demo/plot.png`。每次用**新目录**，旧证据保留。以下是合成示例的示意输出，正式输入需另行计算。

> 14 个试片中有 12 个完整配对。扫描仪减参考仪的配对差中位数为 2 µm，95% 秩区间为 [1, 3] µm。12 对差值都为正，双侧符号检验 p = 0.00048828。区间跨过示例设置的 2 µm 判断线，尚不能据此判定典型偏移超过该值。缺测和试片代表性限制外推。

**复核一对。** [原表](example/film.csv) 第 4、5 个数据记录是同一次导出的 R04。第 6 个记录 R05 是另一次读数。第 2 片的扫描值取 (59 + 61) / 2 = 60 µm，减去参考值 58 µm，得到 2 µm。第 13 片有缺测码，第 14 片没有扫描记录。这两种原因在 `units.jsonl` 分列。第 12 片差值 10 µm 标记后仍保留。

| 示例字段 | 定义 |
|---|---|
| `read_id` / `coupon` | 读取事件号 / 独立制备的试片号。只合并已确认的同号全字段副本 |
| `gauge` / `film_um` | `ref` 参考仪、`scan` 扫描仪。膜厚单位 µm，非负。`ND` 表示未取得读数，不代表零 |
| `series` / `day` | 配方标签 / 测量日。示例设定没有批内依赖，真实批次结构需查原始设计 |

## 检查、重放和破坏性对照

```sh
python -X utf8 -B stats.py check demo
python -X utf8 -B stats.py replay demo --out replayed
python -X utf8 -B selfcheck.py --out checks
```

第一条检查文件摘要、分母与报告一致性。对于已估计的主效应，还会用 Python 标准库按纳入行号从原值重算，返回数值和绝对误差。该复核沿用既定分组，不验证分组的科学依据或所有区间。第二条用校验过的原始值快照重算，无须原数据库。若要用当次代码，在 `demo` 内运行 `python -X utf8 -B code/stats.py replay . --out rerun`。第三条会生成独立测试目录，保留 `checks/plain.txt`、`checks/paired/analysis.json`、`checks/contrast.json`、失败例和合成数据库。打开 `checks/checks.json` 看已通过的检查。测试会对同一份原表改动行序、对比方向、重复键和缺测条件，还会按 SQL 聚合独立核算。

## 换自己的表

```sh
python -X utf8 -B stats.py peek measurements.csv --draft plan.json --save inventory.json
```

1. 阅读实际字典和任务。草案保留列名，空对象需要填写。加入 `case_id`。只保留相关列并补全类型、单位、缺失码和出处。`source` 相对计划文件解析，也支持本地绝对路径。
2. 先用 `"method": "describe"` 概括记录。需要推断时按 [示例计划](example/plan.json) 或 [其他设计](METHODS.md#设计) 补全独立单位、方法、分组、方向和依据。不要照搬示例的阈值或缺失码。
3. 运行 `python -X utf8 -B stats.py run plan.json --out analysis`。核对 `analysis/result.json`，再读报告、图和异常。成功退出码为 0。返回 2 时先查 `status`、`blockers` 或命令错误，修复后换目录重跑。

| 复核问题 | 查看文件 |
|---|---|
| 原表从哪来、如何解析 | `source.json` 文件摘要、表、实际 SQL、字段和行数。`raw.jsonl` 保存原字段值，按数据记录从 1 编号 |
| 做了哪些变更 | `plan.json` 规则，`clean.jsonl` 每条的解析值、问题与保留状态，`quality.json` 原表及保留表统计、分组缺失和异常坐标 |
| 一行是否算一个样本 | `units.jsonl` 的来源行、复测和未纳入原因，`analysis.json` 的 `flow`、`diagnostics`、`sensitivity` 及 `estimate` |
| 结果如何引用 | `result.json` 本地摘要，`report.md` 文字，`plot.svg` 与 `plot.png` 可重绘和预览，`manifest.json` 版本、警告、耗时、文件摘要与命令，`code/` 当次代码 |

版本 1.0。脚本、示例和文档为本项目原创。初次使用先运行自检，修改规则后复跑并记录差异。示例数据可替换。实际运行目录含原表值、文件位置和查询，应按原数据权限保管。反馈问题时只提供脱敏最小复现与版本。涉及聚类、重复随访、删失、权重、混杂调整或实验设计时需另外论证方法。
