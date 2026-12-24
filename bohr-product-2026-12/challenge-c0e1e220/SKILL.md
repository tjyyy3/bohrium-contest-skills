---
name: statistical-analysis-interpretation
description: "对科研表格或 SQLite 数据执行可审计的清洗与统计分析：显式假设检查（Shapiro-Wilk/Levene/独立性与配对结构）、自动参数/非参数检验路由（Student/Welch t、Mann-Whitney、配对 t/Wilcoxon、One-way/Welch ANOVA+Tukey/Games-Howell、Kruskal-Wallis+Dunn、卡方/Fisher 精确检验）、Pearson/Spearman 相关、OLS/Logistic 回归与完整诊断、Holm 与 BH-FDR 多重比较校正、效应量与 95% 置信区间、反因果夸大解读守卫，输出严格校验并对齐任意 output_contract 的 result.json、表格、图件与中文报告。"
---

# 统计分析与结果解读 Skill

## 这个 Skill 做什么

从原始输入数据（CSV/TSV/JSON/XLSX/SQLite）端到端重新审计、无插补清洗并执行统计分析与中文解读：

1. **规则驱动数据清洗与审计**：统一缺失标记、表头与字段规则单位解析/换算（未注明单位自动告警）、硬边界校验、重复记录去重（自动保护配对/纵向重复测量主键）、离群值双规则（IQR 与 Iglewicz-Hoaglin MAD 修正 Z 分数 `0.6745*|x-median|/MAD > 3.5`）仅标记不删除；永不静默插补。
2. **描述统计**：对每个数值变量给出有效样本量 `n`、缺失数与缺失率、均值与 95% t 置信区间、中位数与 95% Bootstrap 置信区间、SD/SEM/IQR/分位数、偏度/峰度及常量列标记；对分类与整数编码分组变量给出频数分布。
3. **显式假设检查与自动参数/非参数检验路由**：
   - **正态性**：Shapiro-Wilk（`3 <= n <= 5000`）或 D'Agostino-Pearson（`n > 5000`），显式检测零方差常量列；
   - **方差齐性**：Levene（median / Brown-Forsythe）与 Bartlett；
   - **独立性与配对结构**：显式声明独立性设计前提；自动识别配对/重复测量设计（宽表 `pre/post`、`before/after` 或长表 `subject_id + within_column` 或 `case.json` 声明）；
   - **两组独立比较**：满足正态（或 `n >= 30` 且 `|skew| < 2`）且方差齐 → **Student t**（合并方差 t 区间）；方差不齐 → **Welch t**（Welch-Satterthwaite 自由度与区间）；非正态/零方差 → **Mann-Whitney U**（Hodges-Lehmann 位置偏移与 95% Bootstrap CI + 秩二列相关 `r_rb` 与 95% CI）；同时报告 Cohen's `d` 与 Hedges' `g` 及 95% CI。
   - **两组配对比较**：差值正态（或 CLT 成立）→ **Paired t**；否则 → **Wilcoxon 符号秩检验**；报告精确统计量、df、p 值、均值差 95% CI、中位差 95% CI、Cohen's `dz`、Hedges' `gz` 与配对秩二列相关及 95% CI。
   - **三组及以上独立比较（含整数编码类别如 `class = 1, 2, 3`）**：正态且方差齐 → **One-way ANOVA + Tukey HSD**；正态方差不齐 → **Welch ANOVA + Games-Howell**；非正态 → **Kruskal-Wallis + Dunn（含结值校正）**；报告 `eta^2`（分层 Bootstrap 95% CI）、`omega^2`、`epsilon^2`（Bootstrap 95% CI）及事后两两比较的 **Holm 与 BH-FDR** 校正 p 值。
   - **分类变量关联**：Cochran 期望频数检查；2×2 稀疏表（最小期望频数 `< 5` 或 `n < 40`）自动路由至 **Fisher 精确检验**（报告比值比 OR 及精确 95% CI），r×c 稀疏表补充 Monte Carlo 精确置换 p 值；报告 **Cramér's V**、偏倚校正 V 与多项式 Bootstrap 95% CI。
4. **相关分析**：成对完整观测同时计算 **Pearson `r`**（含 `t`、`df`、Fisher-z 95% CI）与 **Spearman `ρ`**（含近似 95% CI），基于正态性给出推荐方法，并同时报告 **Holm-Bonferroni（FWER）** 与 **Benjamini-Hochberg（FDR）** 校正 p 值。
5. **OLS 与二元 Logistic 回归及诊断**：
   - 连续结果变量 → **OLS 回归**：经典 SE 与 **HC3 异方差稳健 SE**、系数 95% CI、标准化 `beta`、`R^2`（Bootstrap 95% CI）、`adj R^2`、F 检验、AIC/BIC，以及残差正态性（Shapiro-Wilk）、异方差（**Breusch-Pagan**）、自相关（**Durbin-Watson**）、多重共线性（**VIF**）和强影响点（**Cook's D**）；
   - 二元结果变量 → **二元 Logistic 回归**（纯 NumPy/SciPy MLE）：系数与 Wald `z`/p、**比值比 OR 及 95% CI**、似然比检验（LR χ²/df/p）、McFadden pseudo-`R^2`、**AUC-ROC（Hanley-McNeil 95% CI）**、Brier 分数、**Hosmer-Lemeshow** 校准检验、VIF 与完全分离告警；
   - 仅当输入明确指定情景/干预时才执行 OLS 情景预测（标注观察性关联、非因果及外推警告）。
6. **问题回答、反因果夸大解读守卫与严格落盘校验**：
   - 按 `case.json` 与 `task.md` 提取问题逐条回答，附 `result.json#...` 证据路径；无法映射或超出数据能力（如未来市场预测）标 `unsupported`；
   - 内置 `audit_interpretation_guardrails` 自动审查所有输出解读，杜绝无否定前提的因果夸大（“证明有效”“导致”“证明无差异”等）；
   - 严格落盘后回读校验（拒绝 `NaN`/`Infinity`、核验全部契约字段、全部输出文件存在性、`trace.jsonl` 行数一致、状态与验证结果绝不自相矛盾）。

## 何时使用

- 需要对表格或 SQLite 数据执行完整、可复核的描述统计、假设检查、组间/配对/分类推断、相关与 OLS/Logistic 回归分析；
- 需要把统计量、自由度、精确 p 值、多重比较校正（Holm & BH-FDR）、效应量与 95% CI 绑定到严谨的中文解读；
- 需要处理真实脏数据（缺失、异常、重复记录、混杂单位、零方差常量列、小样本或空输入）并严格对齐 `output_contract`。

不适用：实验方案设计、先验样本量估算、外部领域市场预测或观察性数据上的因果识别；遇到超出范围的问题必须在 `answers` 中诚实标记 `unsupported`。

## 输入读取顺序

1. 完整读取 `/input/task.md`、`/input/case.json` 以及独立契约文档（支持 `result_json_fields`、JSON Schema `properties`/`required` 等任意结构）；
2. 清点全部文件并读取字段字典/清洗规则/单位规则；以只读安全模式读取 SQLite 表及 CSV/TSV/JSON/XLSX；
3. 按数据分布、样本量、变量类型和设计结构自动选择检验方法，优先遵循题面明确指定的方法或目标变量；
4. 所有统计、图表与报告均从当前输入实时重算，不依赖任何预制答案或外部网络。

## 调用方式

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_stats.py --input /input --output /app/output
```

可选参数：

- `--alpha 0.05`：显著性水平（范围 `(0, 1)`，默认 `0.05`）；
- `--no-figures`：跳过图件生成（仅当题面 `output_contract` 不要求 `figures` 时使用）。

本地示例运行：

```bash
python3 -B -X utf8 scripts/run_stats.py --input examples/example_input --output /tmp/stats-example
```

## 输出结构

- `result.json`：含 `case_id`、`status`、`summary`、`dataset`、`data_profile`、`cleaning`、`cleaned_data`、`cleaning_log`、`data_quality_report`、`missing_values`、`outliers`、`duplicates`、`unit_conversion`、`statistics`、`inference`、`effect_sizes`、`confidence_intervals`、`assumptions`、`correlations`、`regression`、`interpretation`、`scenario`、`questions`、`answers`、`plan`、`pipeline`、`trace`、`figures`、`figure_manifest`、`methods`、`uncertainty`、`limitations`、`error_handling`、`reproduce`、`files`、`sources`、`validation`、`output_contract`、`output_contract_binding`、`warnings`、`errors`，并自动绑定任意额外契约字段；
- `report.md`：中文数据分析与结果解读报告；
- `figures/fig01-*.{png,pdf,svg}` 与 `figures/manifest.json`；
- `tables/inventory.csv`、`tables/data_dictionary.csv`、`tables/cleaned_*.csv`、`tables/quality_issues_*.csv`（以及情景表 `tables/scenario_counterfactual.csv`）；
- `trace.jsonl`、`trace.md`、`reproduce_manifest.json`、`inputs/`、`code/`。

## 失败与边界处理

- 空输入或无可读数据表：退出码 `0`，诚实写入 `status="failed"`、`errors`、`limitations`、`validation.passed=false`、`report.md` 与 `trace.jsonl`，不编造结果；
- 极小样本（`n < 3`）、组内零方差/常量列、高缺失率（`>= 20%`）、字段未注明单位、完全分离或矩阵秩亏：逐一识别、安全降级并在 `warnings`/`limitations` 与 `validation` 中透明记录；
- 若任一落盘校验失败且原状态为 `"ok"`，自动降级为 `"partial"`，绝不输出 `status="ok"` 与 `validation.passed=false` 的矛盾结果。

## 依赖与可复现性

- Python 3.12；核心依赖见 `requirements.txt`（`numpy`、`pandas`、`scipy`、`matplotlib`，纯无界面 `Agg`；无需 `statsmodels`）；SQLite 使用标准库 `sqlite3`；
- 所有随机过程（Bootstrap CI、Monte Carlo 精确检验、散点抖动）固定使用随机种子 `20261224`。

## 自检

```bash
python3 -B -X utf8 scripts/validate_package.py
python3 -B -X utf8 scripts/validate_package.py --run-example --run-tests
```
