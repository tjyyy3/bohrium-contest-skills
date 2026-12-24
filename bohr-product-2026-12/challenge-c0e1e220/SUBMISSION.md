# 提交说明：统计分析与结果解读（challenge-c0e1e220）

## 好任务

- 科研人员在实验记录、临床随访、材料性能测定或数据库导出表上做统计分析时，真正导致结论失真的往往不是算不出数字，而是**统计前提与过程失控**：缺失值被静默补零或整行删除不交代、异常值未经识别直接进均值、重复测量被误删或重复记录未去重、三组数据误用两样本 t 检验、非正态小样本硬套参数检验、只报 p 值不报效应量与 95% 置信区间、不做多重比较校正、把观察性关联写成“证明有效/导致”的因果断言，以及换环境后代码无法复算。
- 本题要求构建一个可被 Agent 稳定调用、可完全复跑核验的“统计分析与结果解读”Skill，完整覆盖七类真实科研痛点（缺失值、异常值、重复记录、统计假设、图表选择、代码运行、数据库字段），交付结构化 `result.json`、审计表、出版级图件、执行轨迹与克制严谨的中文解读。

## 好作品

- **单入口可复现架构**：`scripts/run_stats.py --input /input --output /app/output`（可选 `--alpha`、`--no-figures`）；`SKILL.md` 清晰声明触发条件、流程、统计口径与异常处理；`scripts/sci_core.py` 负责只读安全 SQLite/多格式读取、规则清洗与任意 `output_contract` 绑定；`scripts/stats_core.py` 实现全套参数/非参数统计推断、事后检验与回归诊断；`scripts/viz_core.py` 输出 PNG/PDF/SVG 图件与渲染器布局自检。
- **金标准统计严谨性**：
  - **显式假设检查 + 自动路由**：Shapiro-Wilk / D'Agostino-Pearson 正态性检验、Levene (Brown-Forsythe) / Bartlett 方差齐性检验、独立性与配对结构识别；自动在 **Student t / Welch t / Mann-Whitney U**、**Paired t / Wilcoxon 符号秩**、**One-way ANOVA + Tukey HSD / Welch ANOVA + Games-Howell / Kruskal-Wallis + Dunn（含结值校正）**、**卡方 / Fisher 精确检验（2×2 稀疏自动路由）/ Monte Carlo 精确检验** 之间选择并记录路由依据；支持识别整数编码分组列（如 `class = 1, 2, 3`）与全数值数据集。
  - **完整统计报告口径**：每项推断均输出精确统计量、自由度 `df`、精确 p 值、**Holm-Bonferroni 与 Benjamini-Hochberg (FDR)** 双重多重比较校正 p 值、匹配效应量（Cohen's `d` / Hedges' `g` / rank-biserial `r` / Hodges-Lehmann 偏移 / `eta^2` / `omega^2` / `epsilon^2` / Cramér's `V` / OR / `r` / `R^2` / AUC）与 **95% 置信区间**。
  - **OLS & Logistic 回归与完整诊断**：连续结局采用 OLS（经典 SE + **HC3 稳健 SE**、残差正态性、Breusch-Pagan 异方差、Durbin-Watson、VIF、Cook's D 与 Bootstrap `R^2` CI）；二元结局自动采用纯 NumPy/SciPy **二元 Logistic 回归**（OR 及 95% CI、似然比检验、McFadden pseudo-`R^2`、AUC-ROC 95% CI、Brier 分数、Hosmer-Lemeshow 校准与分离告警）。
  - **反因果夸大守卫与严格落盘校验**：内置 `audit_interpretation_guardrails` 检查所有中文/英文解读，杜绝无否定前提的因果夸大；落盘后严格回读 JSON（拒绝 `NaN`/`Infinity`）、校验所有契约字段、输出文件与轨迹一致性，杜绝 `status="ok"` 与 `validation.passed=false` 矛盾。
  - **数据质量与极端边界保护**：永不静默插补；修正 Iglewicz-Hoaglin MAD 修正 Z 公式（`0.6745*|x-median|/MAD > 3.5`）；自动保护配对/纵向 `subject_id` 不被误去重；对空输入、0 行表、极小样本（`n<3`）、零方差常量列、高缺失率与未注明物理单位均诚实告警而不崩溃。
- **公开仓库与纯文本合规**：根目录包含 `GITHUB_URL.txt`（指向本题公开 GitHub 目录），全部提交物为纯 UTF-8 文本，无二进制文件、无 `__pycache__`、无凭据或 API Key。

## 好效果

以下均为本地可复现自测结果（使用合成数据验证，未运行官方隐藏案例，不声称官方分数）：

- **打包合成示例（`examples/example_input`）**：`status="ok"`，`validation` 全部通过（`n_fail=0`），覆盖 16 个 `output_contract` 字段、29 个输出产物与 4 幅 PNG/PDF/SVG 图件；Q1 组间比较（`student_t`，`p≈6.89e-05`，Hedges' `g≈-3.46`，附 95% CI 与 Holm/BH 校正）与 Q2 相关分析（Pearson `r≈0.997`，Spearman `ρ=1.000`）均标记 `supported`；Q3“请预测明年的市场行情”诚实标记 `unsupported` 且未编造数值。
- **统计方法与路由单元测试**：验证了 MAD 修正 Z 离群识别、Student t / Welch t / Mann-Whitney U、One-way ANOVA + Tukey HSD / Welch ANOVA + Games-Howell / Kruskal-Wallis + Dunn、Paired t / Wilcoxon 符号秩、Chi-square / 稀疏 2×2 Fisher 精确检验（含 OR 与 Cramér's V 95% CI）、OLS 全诊断（HC3/BP/DW/VIF/Cook's D）、Logistic 回归（OR/AUC/LR/HL）、零方差常量组、极小样本（`n=1`）及反因果夸大守卫全部通过。
- **多形态端到端集成测试**：
  - **全数值 SQLite + 自定义嵌套 Schema 契约**（模拟无分类变量的材料力学数据库）：`status="ok"`，`validation.passed=true`，无分类列时不出现空 `inference` 失败，成功绑定自定义契约字段并输出 OLS 全诊断；
  - **整数编码三分类数据集**（模拟 `class in {1,2,3}`）：自动将 `class` 识别为 3 组分组变量并执行 One-way ANOVA + Tukey HSD 事后检验，`status="ok"`；
  - **长表重复测量 + 二元结局数据集**：`subject_id` 与 `phase`（`pre`/`post`）被准确识别为重复测量结构，40 行全部保留（未被误去重），自动执行配对检验并对二元 `outcome` 自动拟合 Logistic 回归，`status="ok"`；
  - **空输入烟雾测试**：正常退出（退出码 0），输出合法 `result.json`（`status="failed"` 且附 `errors` 与 `validation`），不崩溃、不编造。

## 文件清单

- `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`requirements.txt`；
- `scripts/run_stats.py`：唯一命令行入口；
- `scripts/sci_core.py`、`scripts/stats_core.py`、`scripts/viz_core.py`：清洗/契约、统计/诊断/守卫、出版级图件；
- `scripts/validate_package.py`：静态规范检查、示例端到端与全套统计/边界自测；
- `examples/example_input/` 与 `examples/README.md`：最小合成调用示例。

## 自检与复现

```bash
python3 -B -X utf8 scripts/validate_package.py --run-example --run-tests
python3 -B -X utf8 scripts/run_stats.py --input examples/example_input --output /tmp/stats-example
```
