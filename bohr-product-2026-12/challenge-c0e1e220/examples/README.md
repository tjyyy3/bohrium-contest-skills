# 合成示例（非官方案例）

`example_input/` 是本地人为构造的小型合成数据，仅用于演示与自检；不是官方隐藏案例，也不是任何真实研究的数据。

## 运行

在包根目录执行：

```bash
python3 -B -X utf8 scripts/run_stats.py --input examples/example_input --output /tmp/stats-example
```

安装到 `/skills/weekly-skill` 后：

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_stats.py --input /input --output /app/output
```

## 输入

- `case.json`：任务说明、3 个问题、`output_contract` 要求的 16 个顶层字段；
- `data.csv`：12 行合成观测（`sample_id`、`group`、`batch`、`temperature`、`yield`、`value2`、`note`）；问题 1 比较 A/B 两组，问题 2 问变量相关，问题 3 无法由数据回答。

## 示意输出（本地跑出的合成示例结果，非官方答案）

运行得到：`status="ok"`，`validation.passed=true`（`n_fail=0`），4 幅图（每幅含 PNG/PDF/SVG）、29 个产物文件：

- 问题 1（`yield` 在 `group` 的 A、B 两组差异）：`supported`。经 Shapiro-Wilk 正态性与 Levene 方差齐性检查自动路由至 Student t 检验，统计量=-6.501，df=10，p≈6.89e-05（附 Holm 与 BH-FDR 校正）；A 均值=36.63，B 均值=43.63，均值差=-7，95% CI [-9.399, -4.601]；Cohen d=-3.753，Hedges g=-3.464（95% CI [-5.29, -1.638]）。报告区分统计显著与实际重要性，不作因果推断。
- 问题 2（`temperature` 与 `yield` 的相关性）：`supported`。Pearson r≈0.997（df=10，95% CI [0.989, 0.999]，p≈1.39e-12，附 Holm 与 BH-FDR 校正）；Spearman ρ=1.000。报告明确相关不等于因果。
- 问题 3（“请预测明年的市场行情。”）：`unsupported`，明确说明缺少变量映射与外部信息，未编造数值。

## 自检

```bash
python3 -B -X utf8 scripts/validate_package.py --run-example --run-tests
```
