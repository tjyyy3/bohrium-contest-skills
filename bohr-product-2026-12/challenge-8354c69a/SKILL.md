---
name: experiment-trend-anomaly-interpretation
description: 解释实验数据的趋势、异常点、可能原因（按证据强度）、复核步骤和后续实验建议，并回指数据文件、字段、阈值与版本；证据不足时明确保留，不编造湿实验或重复实验。
---

# 实验结果解释与异常分析 Skill

## 何时使用

用户给出实验结果文件（表格、曲线导出、多批次/多通道数据、工作簿等）并要求解释趋势、找异常点、分析可能原因、提出复核或后续实验时使用。输出必须区分"数据中观察到的"、"推断的原因"和"待核实的假设"。

## 工作流程

1. **先读契约、数据与元信息**：若处于 Harbor/测评环境，先读 `/input/case.json`（确认 `case_id`、`output_contract`）与 `task.md`，在 `/app/work` 处理材料并输出到 `/app/output/result.json`。一律真实读取原始文件，不凭文件名或领域标签推断内容。缺失字段、乱码、非数值行记入 `limits`，不静默丢弃：
   - **CSV/TSV 与多文件轨迹目录**：用标准库 `csv` 读取；面对大量原始曲线文件时先统计清单、表头、单位与可读性，提取每条轨迹的起止/极值/斜率/饱和特征，损坏或不可读文件记入 `limits` 与 `status`。
   - **多 sheet 工作簿（`.xlsx`）**：遍历**全部**工作表（包括对照、参数、仪器日志与汇总 sheet），记录 `file + sheet + row/col`；无 `openpyxl` 时可用 `zipfile` + `xml.etree` 读取 `xl/worksheets` 与 `xl/sharedStrings.xml`。
   - **MATLAB `.mat`**：优先尝试 `scipy.io.loadmat`（v7.3 尝试 `h5py`）；若均不可用导致无法解析，如实写入 `uncertainties` 并只基于可读材料分析。
   - **PDF 论文/报告**：用可用 PDF 文本/渲染工具真实读取正文与图表，引用精确页码与表号。
   - **显式计算实验**：若任务要求按给定划分、估计器或参数运行计算实验，先在 `/app/work` 真实执行并保存配置与原始输出，再基于实测结果解释；无法运行时写明原因，不编造指标。
2. **趋势、极值与平台**：对每个可分组序列给出方向（上升/下降/平台）、起止区间、变化幅度（相对或绝对）、斜率、最值点定位与样本数；点数不足时写“点数不足，不能判断趋势”。末段平台须结合末段斜率与全序列趋势校验，避免单点尖峰拉大极差导致误判平台；拐点须结合原始读数定位并写出依据的记录位置。
3. **异常点、维度分组与对照比较**：按样本/批次/通道/孔位/时间点定位，保留维度元信息并做 `anomaly_groups` 聚合（区分单点孤立异常与同批次/同通道聚集异常）。给出字段值、判定阈值、规则、`stat_basis`/`deviation_basis`，以及与自身序列稳健中位数/MAD（或相同位置重复组）的偏离。若输入标明对照组（`control`），计算各序列与对照的中位数偏离，但**绝不把对照组与实验组合并建立同一异常阈值**；未标明对照时记入 `uncertainties`。阈值须来自输入或明确写出默认值；未超阈值写“未检出超阈值异常点”，不得写“数据无异常”。
4. **质量异常与来源歧义保留**：主动检查并保留以下情况：① 单位不一致或单位歧义（保留原始单位与数值，不做静默折算；若换算须列明换算系数并保留原值）；② 方法/阈值口径歧义（输入存在多套口径或缺失阈值时在 `uncertainties` 并列说明）；③ 读数超量程或平顶饱和（如连续多点卡在相同极值或上下限）；④ 重复数不足或对照缺失；⑤ 汇总表、原始轨迹与文献正文结论冲突（并列列出双方来源定位与差异）。
5. **可能原因（竞争性备选假设）**：按证据强度排序（`high > medium > low > insufficient`）；给出**多条竞争性假设**时，每条均须标明支持证据、排除证据、把相关误当因果的风险及判别依据。无候选原因或证据不足时标 `insufficient`，说明缺少哪些信息（原始记录、仪器日志、批次映射等）。
6. **复核步骤、后续实验与建议性方案**：复核步骤逐条可执行（回看原始文件/sheet/字段版本、核对阈值与位置、检查同批次/同通道对照、独立重复测量、核对样本编号），每条绑定证据来源。需要提出 `experiment_plan`、`basis_and_risks`、`confirmations` 时，覆盖假设与变量、对照组、设备材料、时间成本、参数范围、风险和异常六类要素；未提供的参数/资源/时间成本写“待确认”，确认项默认 `unconfirmed`，方案状态保持 `proposed_not_executed`，不得声称已做湿实验或重复实验。
7. **交付**：保留 `output_contract` 全部字段并加 `case_id`，`evidence` 指向实际读取的文件/sheet/页码/字段，`status` 取诚实状态（存在跳过行、混用单位或不可读文件时为 `partial`）。脚本辅助可用 `scripts/analyze_experiment.py`。

## 输出结构（result.json 默认）

```json
{
  "case_id": "...",
  "result": {
    "summary": "一句话结论与限制",
    "trends": [{"series": "...", "direction": "rise|fall|plateau|insufficient_points", "n": 0, "slope": 0.0, "plateau_from_x": null, "evidence": "..."}],
    "anomalies": [{"record_id": "...", "series": "...", "x": 0, "y": 0, "dimensions": {}, "deviation": 0, "z": 0, "stat_basis": "series|replicate_group|pooled", "rule": "...", "threshold": 0, "evidence": "..."}],
    "anomaly_groups": {"by_series": {}, "by_batch": {}, "by_channel": {}},
    "control_comparison": {"status": "compared|not_identified", "control_series": [], "series_vs_control": []},
    "possible_causes": [{"cause": "...", "evidence_strength": "high|medium|low|insufficient", "support": "...", "exclude": "..."}],
    "verification_steps": [{"step": "...", "evidence_ref": "..."}],
    "next_steps": [{"step": "...", "rationale": "..."}],
    "experiment_plan": {"status": "proposed_not_executed", "hypotheses": [], "variables": [], "controls": [], "steps": [], "parameters": {}, "resources": [], "time_and_cost": "...", "readout_criteria": [], "targets": [], "missing_inputs": []},
    "basis_and_risks": {"basis": [], "risks": [], "anomaly_handling": []},
    "confirmations": [{"item": "...", "kind": "safety|ethics|equipment|expert", "status": "unconfirmed"}],
    "coverage": {"n_records": 0, "n_series": 0, "fields": [], "checks_performed": []}
  },
  "evidence": [{"material_id": "...", "supports": "..."}],
  "status": {"code": "success|partial|unable_to_determine|failed", "reason": ""},
  "uncertainties": []
}
```

契约字段名不同时按契约改名并保留同样内容。契约中的"实验方案 / 依据与风险 / 确认项"分别对应 `experiment_plan / basis_and_risks / confirmations`。输入没有 x 字段时异常点的 `x` 为 `null`，位置由 `record_id` 与 `series` 确定。

## 诚实边界

- 未读数据不改写数据；无法读取时给 ERROR 与非零退出码，不编造分析。
- 异常阈值、原因候选、支持/排除证据必须可回指；证据不足标 `insufficient`。
- 不把统计关联写成因果；不声称已做未做的实验或重复。
- 实验方案只是建议：未执行、未确认的内容如实标注，不把待确认的参数、资源或审批写成已知事实。
- 术语/字段/单位以输入为准；转换时写明。

## 自测

```powershell
python -B -X utf8 tests/run_self_tests.py
```
