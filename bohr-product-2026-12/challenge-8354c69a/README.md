# 实验结果解释与异常分析 Skill

把"看数据、说趋势、找异常、归原因、定复核"做成可复用 Skill：先读数据与元信息，再给趋势、异常位置与阈值、按证据强度排序的**待核实假设**、可执行复核步骤和后续实验建议。所有结论回指数据文件、字段、阈值与版本；证据不足如实保留。

## 文件

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | Skill 入口（frontmatter + 流程 + 诚实边界 + result.json 默认结构） |
| `scripts/analyze_experiment.py` | 确定性分析：趋势/平台、按序列判定的稳健 z 异常点（可选与重复记录比较）、候选原因、复核与后续建议、实验方案草稿 |
| `validate_output.py` | 校验 result.json 结构、阈值/证据字段、状态一致性、方案类字段 |
| `references/criteria.md` | 判定规则与诚实口径 |
| `examples/minimal_config.json` | 合成示例数据（2 序列 24 点 + 1 个明显异常） |
| `examples/case.json`、`examples/expected_result.json` | 示例 case 与预期输出 |
| `tests/run_self_tests.py` | 47 项自测（示例 + 对抗夹具） |

## 快速开始

```powershell
python -B -X utf8 scripts/analyze_experiment.py examples/minimal_config.json --out result.json
python -B -X utf8 validate_output.py result.json --case examples/case.json
python -B -X utf8 tests/run_self_tests.py
```

## 输入

JSON 配置：`case_id`、`dataset{name,version,fields{x,y},records[]}`、`thresholds{anomaly_z,anomaly_abs,anomaly_basis,reference_group_field}`、`candidates[]`（原因假设 + 支持/排除证据 + 强度）、`repeat_design`、可选的 `experiment_plan` / `basis_and_risks` / `confirmations`（提供后原样保留）。记录字段：`id`、`series/sample/batch`、`x`、`y`（支持字符串数字，非数值行被跳过并记入 `limits`，此时状态为 `partial`）。

- `anomaly_basis="value"`（默认）：与自身序列的中位数比较。
- `anomaly_basis="replicate"`：与同一参照组中相同 `x` 的其他记录比较，适合对齐的重复曲线。

## 输出（result.json）

- `result.summary / trends / anomalies / anomaly_groups / control_comparison / possible_causes / verification_steps / next_steps / coverage / limits / analysis_method`
- `result.experiment_plan`（方案，状态 `proposed_not_executed`，缺的输入列在 `missing_inputs`）、`result.basis_and_risks`、`result.confirmations`
- 顶层 `case_id / result / evidence / status / uncertainties`

## 诚实边界

- 数据不可读/非对象 → ERROR + 退出码；空数据 → `status=unable_to_determine`，不编造趋势或异常。
- 未检出超阈值异常时写"未见超阈值异常不代表数据无异常"，绝不写"数据无异常"。
- 异常点按各自序列判定；序列点数不足 3 时回退为合并统计量并在输出中注明。
- 原因只能是假设并标证据强度；缺候选原因时标 `insufficient` 并说明缺哪些材料（仪器日志、批次映射、原始记录）。
- 不编造湿实验或重复实验；未提供重复测量时在 `uncertainties` 明确。实验方案是建议，安全、伦理、设备、专家确认项默认均为 `unconfirmed`。
- 异常点必带 record_id/序列/x/y/阈值/规则/证据。
- 示例为合成数据，非真实实验结论。
