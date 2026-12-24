---
name: scientific-data-visualization
description: "将科研表格（CSV/TSV/JSON/XLSX）或 SQLite 数据清洗（不插补、逐值审计）后生成可复现、可审计的出版级图件（PNG 300 dpi + PDF Type-42 + SVG，含多面板 A/B/C/D、小提琴/箱线/分组误差线/散点回归/相关热图/时序/配对/对数坐标），并输出图表选型与排除理由、色盲灰度检查、源数据一致性校验、独立复现脚本与动态绑定 output_contract 的 result.json；不编造数据，失败如实报告。"
---

# 科研数据可视化 Skill

## 这个 Skill 做什么

读取输入目录中的真实数据表与题面，按 `case.json` / `task.md` / `output-contract.*` 的要求交付一条从原始数据表到可投稿图件的完整、可复核链条：

- **数据清点与无插补清洗**：清点所有表格与 SQLite 数据库（记录 sha256），读取数据字典/字段规则/单位（含列名括号单位），执行无插补规则清洗并输出逐值审计表；
- **图表选型与排除理由**：根据数据类型与分析目的生成推荐图型及理由，并明确说明为何不推荐误导性图型（如无序比较不用饼图、非负柱图不截断零基线、时间序列不用并列柱、不叠加误导性双纵轴）；
- **出版级多图型渲染**：支持 `group_compare`/`bar`（支持 `ci95`/`sd`/`se`/`iqr` 误差线明示与零基线保护）、`box`（纵/横自适应）、`violin`（核密度+内置 IQR 箱线+均值+个体点）、`distribution`（`density=True` 概率密度直方图+高斯 KDE+均值/中位数）、`scatter`（OLS 拟合+95% 均值置信带+Pearson/Spearman+分组形状/颜色+对数坐标）、`correlation`/`heatmap`（固定 `[-1, 1]` `RdBu_r`+逐格数值）、`time_series`、`category_bar`（单变量与分组）、`paired`、`multi_panel`（A/B/C/D 出版级多面板组合图）；
- **三项自动审计**：每幅图均经过**布局审计**（可见文本重叠与最小字号 ≥ 6.5 pt）、**色盲/灰度可读性审计**（Okabe-Ito 色板、Viénot 色觉模拟距离、BT.709 灰度亮度差及非颜色冗余编码）、**源数据一致性校验**（独立复算样本量、均值/中位数、相关系数、零基线等）；
- **出版级导出与复现包**：每幅图同步导出 PNG（300 dpi）、PDF（TrueType `fonttype=42` 嵌入）、SVG（可编辑矢量文字 `svg.fonttype='none'`），支持期刊栏宽预设（`single_column` 85 mm / `one_half_column` 120 mm / `double_column` 180 mm / `wide` 218 mm）；输出 `code/reproduce_figures.py`、`inputs/`、`reproduce_manifest.json`（含依赖版本、字体状态、随机种子与图件 sha256）。

## 何时使用

- 需要把科研表格（CSV/TSV/JSON、可用时的 XLSX）或 SQLite 数据库制作成可直接进入投稿或正式报告的规范图件；
- 需要明确的图表选型依据、单位与误差线定义、图例、显著性/相关性标注、色盲与灰度友好配色、面板编号与出版导出规格；
- 需要保证图中每一视觉元素与源数据一致，且他人可按记录与代码独立复跑。

**适用边界与不适用场景**：
- 不负责实验设计、统计方法创新、论文正文写作与人工平面后期美化；
- 若输入目录无可读数据表、数据表清洗后为 0 行或缺少可绘图列，本 Skill **不会编造数据或假图**，而是如实输出 `status="failed"`、`validation.passed=false` 与完整错误说明。

## 输入读取顺序

1. 完整读取 `/input/task.md`、`/input/case.json` 以及目录中可能存在的独立契约/规则文件（如 `output-contract.md`、`dictionary.csv`、`rules.json`）；
2. 以实际文件清点结果为准（`result.sources`、`tables/inventory.csv`），不依据标签猜测内容；
3. 读取数据字典、字段规则与单位信息（包括表头括号单位，如 `strength (MPa)`、`temperature (°C)`）后再执行无插补清洗；
4. 图件计划优先级：`case.json` 显式列表（`figures`/`figure_specs`/`charts`/`plots` 等）> `task.md` 中解析出的显式作图条款 > 数据驱动的 `detect_auto_plan`（含多面板综合图）。若需要特殊定制图型，可在 `scripts/viz_core.py` 扩展后重跑并保持 `output_contract_binding` 与 `figures/manifest.json` 同步。

## 调用方式

安装后的 Skill 位于 `/skills/weekly-skill`。在容器中执行：

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_viz.py --input /input --output /app/output
```

本地包目录中运行示例：

```bash
python3 -B -X utf8 scripts/run_viz.py --input examples/example_input --output /tmp/viz-example
```

- `--input`：输入目录（包含 `case.json`、`task.md` 及数据文件，默认 `/input`）；
- `--output`：输出目录（自动创建，写出 `result.json` 及全部产物）；
- 离线运行、无网络访问、无交互提示、不读取 `/skills` 之外的任何隐藏文件；
- 使用 `-B` 防止生成 `__pycache__`。

## 工作流程

1. **清点与动态契约识别**：遍历输入目录记录文件大小与 sha256，读取 `case.json`/`task.md`/`output-contract.*`，识别全部必需顶层字段；不可解析的文件如实记录在 `warnings`/`errors`。
2. **规则清洗与画像**：识别数值/分类/日期列（严格区分真正的主键 ID 与普通分组列，避免误去重），统一缺失标记/检出限、单位换算与硬边界审计；**绝不插补缺失值，离群值仅按 IQR/MAD 标记不删除**。
3. **图表选型与排除说明**：基于数据类型与分析目的生成图件计划与 `chart_selection`（含推荐理由与不推荐替代图型的原因）。
4. **出版级渲染与字体自适应**：优先自动检测系统 CJK 字体（`Microsoft YaHei`/`Noto Sans CJK SC`/`WenQuanYi` 等）；若容器未安装中文字体，画布装饰文字自动切换为规范英文排版以避免方框乱码，同时在 `result.json`/`report.md` 保留完整 UTF-8 中文图注与报告，并在 `warnings` 中诚实提示任何含中文字符的列名。每幅图导出 PNG 300 dpi + PDF Type-42 + SVG。
5. **三项审计与 14 项严格自检**：逐图检查布局无重叠、最小字号 ≥ 6.5 pt、色盲/灰度可读性与源数据数值一致性；写出 `figures/manifest.json`、`code/reproduce_figures.py`、`reproduce_manifest.json`、`report.md`、`trace.jsonl`/`trace.md` 与 `result.json`，并做写后 JSON 校验。
6. **诚实状态判定**：仅当图件数 > 0、无错误、14 项自检全部通过且无显式请求跳过时才写出 `status="ok"`；否则按实写出 `status="partial"` 或 `status="failed"`，杜绝 `status="ok"` 与 `validation.passed=false` 矛盾。

## 输出结构（result.json 与产物目录）

`result.json` 顶层包含：`case_id`、`status`、`summary`、`dataset`、`data_profile`、`cleaning`、`statistics`、`chart_selection`、`figures`、`figure_manifest`、`captions`、`encodings`、`export_specs`、`accessibility`、`data_consistency`、`report`、`trace`、`validation`、`limitations`、`uncertainty`、`error_handling`、`sources`、`reproduce`、`files`、`output_contract`、`output_contract_binding`、`warnings`、`errors`，并自动补齐并绑定题面 `output_contract` 要求的全部顶层字段。

主要输出文件：
- `result.json`：结构化契约结果、图件元数据、三项审计与 14 项校验；
- `report.md`：中文可视化报告（清洗口径、图表选型与排除理由、逐图编码/统计/图注/审计与复现说明）；
- `figures/fig01-*.{png,pdf,svg}` … 与 `figures/manifest.json`；
- `tables/inventory.csv`、`tables/data_dictionary.csv`、`tables/cleaned_00.csv`、`tables/audit_00.csv`；
- `code/reproduce_figures.py`、`code/*.py`、`inputs/`、`reproduce_manifest.json`；
- `trace.jsonl`、`trace.md`：真实执行轨迹。

## 可复现性、数值与随机性

- 所有清洗、统计量、回归拟合与图件均基于当前输入实时计算，不含任何预制答案或隐藏数据；
- 随机过程（散点抖动、超大规模点抽样、配对线抽样）统一使用固定种子 `20261224`，同输入重跑结果完全一致；
- 输出目录自带原始输入快照 `inputs/`、完整执行代码 `code/`、独立脚本 `code/reproduce_figures.py` 与记录 Python/NumPy/Pandas/SciPy/Matplotlib 版本及各图件 sha256 的 `reproduce_manifest.json`。

## 失败与边界处理

- 无可读数据表、表清洗后为 0 行、或所有列均无法支持绘图时：不生成假图，`result.json` 写 `status="failed"`、`validation.passed=false` 与明确 `errors`/`limitations`，退出码 0 便于评测器读取报告；
- 部分输入文件损坏（如损坏 JSON/CSV）但存在有效主表时：损坏文件在 `warnings`/`dataset.unreadable_tables` 中明确报告，不静默忽略；
- 请求对数坐标但存在非正值（≤ 0）时：不静默丢弃数据，回退线性坐标并记录警告；
- 未知的 `output_contract` 顶层字段：保留字段并以透明摘要映射，在 `output_contract_binding` 与 `uncertainty` 中显式说明。

## 依赖

- Python 3.12（标准库 + 下列科学计算库）；
- `numpy`、`pandas`、`scipy`、`matplotlib`（headless `Agg` 后端）；
- `openpyxl` 可选（仅当输入包含复杂 `.xlsx` 且需要替代内置 stdlib xlsx 解析器时）；
- 详见 `requirements.txt`。

## 自检

```bash
python3 -B -X utf8 scripts/validate_package.py
python3 -B -X utf8 scripts/validate_package.py --run-example
```

`--run-example` 自动运行 7 组离线端到端测试：打包合成示例、空输入失败路径、零行 CSV/损坏 JSON 失败路径、SQLite 多变量含单位数据库、全部 14 种图型与对数/误差线/多面板组合压力测试、外部 `output-contract.md` 动态契约绑定、以及中文列名/单位换算/常量列防护与双跑确定性校验。本包不含任何正式案例输入或答案。
