# 合成示例（非官方案例）

`example_input/` 是本地人为构造的小型合成数据，仅用于演示与自检；不是官方隐藏案例，也不是任何真实研究的数据。

## 运行

在包根目录执行：

```bash
python3 -B scripts/run_pipeline.py --input examples/example_input --output /tmp/agent-example
```

安装到 `/skills/weekly-skill` 后：

```bash
python3 -B /skills/weekly-skill/scripts/run_pipeline.py --input /input --output /app/output
```

## 输入

- `case.json`：任务说明、3 个问题、`output_contract` 要求的字段；
- `data.csv`：12 行合成观测，包含 `sample_id`、`group`、`batch`、`temperature`、`yield` 等字段；问题 1、2 可由数据回答，问题 3 不能由数据回答。

## 示意输出（本地跑出的结果，不是官方答案）

本次运行得到：`status="ok"`，`validation.passed=true`（`n_fail=0`），4 幅图、30 个登记文件（含 `reproduce_manifest.json`、`inputs/`、`code/` 与 `trace.jsonl`）。

- 问题 1（temperature 增加 10% 时 yield 的预测变化）：`supported`。OLS 情景模型给出约 +2.675，95% CI [2.533, 2.817]，R²≈0.994，n=12；报告注明这是观察性关联、非因果。
- 问题 2（temperature 与 yield 的相关性）：`supported`。Pearson r≈0.997，p≈1.39e-12；Spearman ρ=1.000。报告注明相关不等于因果。
- 问题 3（请预测明年的市场行情）：`unsupported`，说明缺少可映射变量与外部信息，未编造数值。

以上数字仅对应这份合成数据，随数据/环境/参数变化。完整信息见输出目录的 `result.json`、`report.md`、`data_quality_report.json`、`figures/`、`trace.jsonl`。

## 自检

```bash
python3 -B scripts/validate_package.py --run-example
```
