# 判定口径（实验解释与异常分析）

## 趋势

- 方向按序列首末变化 `y_last - y_first` 与全序列幅度 `max-min` 比较：变化 ≤ 10% 幅度记 `plateau`，否则上升/下降。
- 斜率 `(y_last - y_first)/(x_last - x_first)`（x 不可用时为 `null`）。
- 点数 < 2 或可用 y < 2 记 `insufficient_points`，不下趋势结论。
- 平台：末三分之一取值幅度 ≤ 全序列幅度 20% 且末段斜率绝对值 ≤ 总斜率绝对值 25% 时给出 `plateau_from_x`（防止单点尖峰拉大全距造成假平台）。
- 最值与拐点：输出 `min_point` / `max_point` 定位；拐点需结合原始读数判断，并在 `trends` 的说明中写明依据的记录位置。

## 异常（按序列判定，不合并）

- 每个点只与**自身序列**（样本/批次/通道/孔位等 `series` 字段）的稳健中心比较：中心 `median`，尺度 `MAD`；`z = 0.6745*(y - median)/MAD`；MAD=0 时用该序列的样本标准差。
- 基线不同的序列互不影响：一个批次整体水平高，不会掩盖另一批次的真实异常，也不会把正常批次判成异常。
- 序列可用点数 < 3 时回退为全体记录的合并统计量，anomaly 的 `stat_basis` 写 `pooled` 并在 `limits` 说明；按序列判定时为 `series`。
- 对齐的重复曲线或重复测量可用 `thresholds.anomaly_basis = "replicate"`：与同一参照组（`thresholds.reference_group_field`，缺省为全部记录）中相同 x 的其他记录的中位数比较，此时 `stat_basis = replicate_group`、`deviation_basis = replicate`；同 x 的其他记录不足 2 个时回退为按序列比较。
- 绝对规则 `|偏差| > anomaly_abs`；稳健规则 `|z| > anomaly_z`（默认 3.5）。命中任一即标记。
- 每条异常输出 `record_id / series / x / y / dimensions / deviation / deviation_basis / robust_median / mad / z / stat_basis / reference_n / reference_value / rule / threshold / evidence`，同时在 `anomaly_groups` 中按 `series / batch / channel / well / x` 聚合；输入没有 x 字段时 `x` 为 `null`，位置由 `record_id` 与 `series` 确定。
- 对照比较：仅在输入显式标识 `control_series` 或 `role="control"` / `is_control=true` 时生成 `control_comparison`（计算相对对照中位数的差值，但不合并建阈值）；未标识时如实记入 `uncertainties`。
- 质量例外：检测到多套 `unit` 混合、或读数连续命中相同极值/上下限（疑似超量程饱和）时，记入 `limits` 与 `uncertainties`；混用单位时 `status` 标为 `partial`。
- 未命中时写"未检出超阈值异常点"，并注明这不等于数据无异常。
- 阈值可来自输入配置；默认值必须在输出中写明。

## 原因（仅假设）

- 候选原因来自输入 `candidates`；缺省时输出 `insufficient` 的"待核实"条目，说明缺少哪些信息。
- 每条原因给出 `evidence_strength`（high/medium/low/insufficient）、`support`、`exclude`；不得把关联写成因果。
- 缺少重复测量时，将"无法判断是否可复现"记入 `uncertainties`。

## 复核与后续

- 复核步骤绑定证据：异常记录 ID、阈值、数据文件与版本。
- 后续实验建议针对局限（单批次、点数不足、无重复、无对照）；不得声称已执行。

## 实验方案、依据与风险、确认项（建议，不执行）

- `experiment_plan` 由输入中的异常对象、候选原因与复核步骤生成，`status` 固定为 `proposed_not_executed`；输入未提供的变量、参数、资源写"待确认"并列在 `missing_inputs`，不编造。
- `basis_and_risks` 列出数据依据（数据集、版本、记录数、异常对象）与风险（无重复测量、记录缺失、归因未成立等）。
- `confirmations` 默认列出安全、伦理、设备可用性、专家确认四项，均为 `unconfirmed`；未经确认的建议不得写成可执行事实。

## 状态

- `success`：全部记录参与分析并完成；`partial`：部分记录/字段缺失（如非数值行被跳过）但可分析；`unable_to_determine`：无可用记录或关键字段缺失；`failed`：无法读取/解析。非 success 必须给 `reason`。
