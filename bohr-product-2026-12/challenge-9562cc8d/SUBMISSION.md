# 提交说明：科研数据可视化（challenge-9562cc8d）

## 好任务

- **真实科研痛点**：科研数据可视化并不是“调包画张图”，而是一条从原始数据表到可投稿图件的严格证据链。通用 Agent 常见失败包括：图表与数据结构不匹配（无序分组画饼图、时序画并列柱）、直方图计数纵轴与 KDE 密度混画、非负柱图截断零基线、未标清单位与误差线含义（SD / SE / 95% CI）、色觉障碍与灰度打印不可辨、容器缺少 CJK 字体导致中文方框乱码、无图件与源数据的一致性校验、清洗口径未记录导致他人无法复算。
- **题目价值**：本课题要求 Skill 接收真实科研表格（CSV/TSV/JSON/XLSX）或 SQLite 数据库及动态 `output_contract`，输出**可直接核验、可直接用于投稿或正式报告的出版级图件、独立绘图代码、完整图注与审计证据链**，并在空表/坏表等异常场景下如实报告失败，绝不编造数据点或伪造图件。

## 好作品

- **入口与模块结构**：
  - `SKILL.md`：包含规范 YAML frontmatter（`name`、`description`）与完整输入读取顺序、调用命令、图型能力、三项审计、输出契约和失败边界；
  - `scripts/run_viz.py`：唯一命令行入口（`python3 -B -X utf8 scripts/run_viz.py --input <in> --output <out>`）；
  - `scripts/sci_core.py`：输入清点（sha256）、SQLite/CSV/TSV/JSON/XLSX 发现、表头括号单位与规则解析、无插补规则清洗（严格区分主键 ID 与普通分组列避免误去重）、动态 `output_contract` 绑定（兼容 `case.json` 与外部 `output-contract.md`）与复现包导出；
  - `scripts/viz_core.py`：出版级渲染引擎，支持 10+ 种图型与选项——分组均值/误差线+个体点（`group_compare`，支持 `ci95`/`sd`/`se`/`iqr` 明示与非负零基线保护）、箱线图（`box`，纵/横自适应）、小提琴图（`violin`，核密度+内置 IQR 箱线+均值菱形+个体点）、概率密度分布图（`distribution`，`density=True` 与高斯 KDE 同尺度）、散点+OLS 回归+95% 均值置信带（`scatter`，支持分组形状颜色与 `log_x`/`log_y` 对数坐标）、发散色标相关矩阵热图（`correlation`，固定 `[-1, 1]` `RdBu_r`+逐格数值）、时间序列（`time_series`）、类别计数条形图（`category_bar`，单变量与分组）、配对比较图（`paired`）与出版级多面板组合图（`multi_panel`，粗体面板编号 A/B/C/D）；
  - `scripts/stats_core.py`：假设检验（正态性、方差齐性、Welch/Student t、Mann-Whitney、ANOVA/Welch ANOVA/Kruskal-Wallis、配对检验、Holm/BH 多重校正、效应量与置信区间）；
  - `scripts/validate_package.py`：静态打包规范校验 + 7 组端到端离线自测套件。
- **核心新增能力与审计保障**：
  1. **图表选型与排除理由（`chart_selection`）**：每幅图均记录数据类型、分析目的、选型依据以及**为何不选用误导性替代图型**（如饼图、无个体点柱图、截断基线柱图、双纵轴、彩虹色标等）；
  2. **三项自动化逐图审计**：每幅图同时输出**布局审计**（可见文本零重叠、最小字号 ≥ 6.5 pt、预留底部 provenance 空间避免碰撞）、**色盲/灰度可读性审计**（Okabe-Ito 色板、Viénot 色觉模拟距离、BT.709 灰度亮度差、标记/线型/纹理/数值冗余编码）与**源数据一致性校验**（独立复算 `n_rows_used`、组均值、Pearson r、相关矩阵及零基线）；
  3. **出版级导出与 CJK 字体自适应**：每幅图同步导出 PNG（300 dpi）、PDF（TrueType `pdf.fonttype=42` 嵌入）、SVG（`svg.fonttype='none'` 可编辑文字），按期刊栏宽（85 / 120 / 180 / 218 mm）规范排版；自动检测系统 CJK 字体，无中文字体容器自动切换规范英文画布排版避免乱码并在元数据/报告保留完整 UTF-8 中文；
  4. **完整可复现与诚实失败**：输出 `code/reproduce_figures.py`、`code/*.py`、`inputs/` 与记录 Python/NumPy/Pandas/SciPy/Matplotlib 版本、随机种子 `20261224` 及图件 sha256 的 `reproduce_manifest.json`；严格保证 `status="ok"` 仅在 `validation.passed=true` 且无错误时出现，空表/坏表如实输出 `status="failed"` 与 `validation.passed=false`。
- **公开仓库链接**：根目录 `GITHUB_URL.txt` 提供本题公开目录链接：`https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-9562cc8d`。提交包仅含纯 UTF-8 文本文件，不含二进制图件、缓存或任何凭据。

## 好效果（本地离线自测，非官方评分）

使用 `python -B -X utf8 scripts/validate_package.py --run-example` 运行全量静态检查与 7 组离线端到端测试，实测 **131/131 项检查全部通过（0 失败、0 警告）**：

| 测试场景 | 验证重点 | 实测结果 |
|---|---|---|
| 静态打包规范 | 文件数 ≤ 48、体积 < 1.8 MB、纯 UTF-8、零二进制/缓存/凭据、`SKILL.md`/`SUBMISSION.md`/`GITHUB_URL.txt` | **PASS**（12 文件，约 305 KB） |
| 1. 打包合成示例 (`examples/example_input`) | CLI 子进程端到端、自动图件计划（含 `multi_panel` A–D）、9 个 `output_contract` 字段、14 项自检 | **PASS**（`status="ok"`，6 幅图 × 3 格式，36 个产物文件，14/14 自检通过） |
| 2. 空输入烟雾测试 | 无数据表时不崩溃、不伪造图件、状态与校验一致 | **PASS**（退出码 0，`status="failed"`，`validation.passed=false`，0 假图） |
| 3. 零行 CSV + 损坏 JSON | 空数据行与损坏文件不产生矛盾的 `status="ok"`，损坏原因暴露在 `warnings`/`errors` | **PASS**（退出码 0，`status="failed"`，明确报告 `corrupt.json` 解析失败） |
| 4. SQLite 多变量含单位数据库 | SQLite 建表读取、非主键分组列 `sample_group` 不被误去重（60/60 行完整保留）、表头单位提取（`MPa`、`kg/m3`、`day`）、多图审计 | **PASS**（`status="ok"`，6 幅图，14/14 自检通过，0 文本重叠） |
| 5. 全图型压力测试（10 类不同图型） | 分组分布、`sd` 误差线柱图、8 组水平箱线图、小提琴图、`log_x` 分组散点、Spearman 热图、分组时序、分组类别柱图、配对图、A/B/C/D 多面板图 | **PASS**（`status="ok"`，10/10 图型零跳过，48 个产物文件，布局/色盲灰度/源数据一致全通过） |
| 6. 外部 `output-contract.md` 动态契约 | 自动解析独立契约文档并精准绑定 7 个专题字段 + 透明处理未知字段 `custom_unseen_key` | **PASS**（`status="ok"`，8/8 契约字段非空，`output_contract_binding` 与 `uncertainty` 如实记录） |
| 7. 中文列名、单位换算、常量列与双跑确定性 | `kg`→`g` 精确换算（实测均值 `615.0 g`）、常量列散点不报错不发警告、双次独立运行数值完全一致 | **PASS**（双跑均 `status="ok"`，14/14 自检通过，确定性复现） |

> 注：以上均为本地合成夹具上的离线自测证据，不冒充官方隐藏案例评测分数；官方对照与评分由平台在固定案例上统一执行。

## 文件清单

- `SKILL.md`：Skill 本体定义、调用方式、流程、契约与失败边界；
- `SUBMISSION.md`：本提交说明（好任务 / 好作品 / 好效果）；
- `GITHUB_URL.txt`：公开 GitHub 作品目录链接；
- `requirements.txt`：Python 运行依赖说明；
- `scripts/run_viz.py`：主入口脚本；
- `scripts/sci_core.py`：清点、规则清洗、单位提取、动态契约绑定与复现包生成；
- `scripts/viz_core.py`：出版级多图型渲染、选型理由、布局/色盲灰度/源数据一致性审计；
- `scripts/stats_core.py`：统计检验、效应量、置信区间与多重校正；
- `scripts/validate_package.py`：静态包检查与 7 组端到端离线自测；
- `examples/example_input/case.json`、`examples/example_input/data.csv`、`examples/README.md`：最小合成示例与调用说明。

## 自检与复现命令

```bash
python3 -B -X utf8 scripts/validate_package.py
python3 -B -X utf8 scripts/validate_package.py --run-example
```
