---
name: experiment-trend-anomaly-interpretation
description: 解释实验数据的趋势、异常点、可能原因（按证据强度）、复核步骤和后续实验建议，并回指数据文件、字段、阈值与版本；证据不足时明确保留，不编造湿实验或重复实验。
---

# 实验结果解释与异常分析 Skill

## 何时使用

用户给出实验结果文件（表格、曲线导出、多批次/多通道数据、工作簿等）并要求解释趋势、找异常点、分析可能原因、提出复核或后续实验时使用。输出必须区分"数据中观察到的"、"推断的原因"和"待核实的假设"。

## 工作流程

1. **先读数据与元信息**：确认数据文件、字段/单位、记录粒度（样本/批次/通道/孔位/时间点）、版本或快照标识。缺失字段/乱码/非数值行记入限制，不静默丢弃。材料可能是 CSV、xlsx、.mat 或仪器导出：CSV 用标准库 `csv` 读取；xlsx 在没有 openpyxl 时可用 `zipfile` + `xml.etree` 读取 `xl/worksheets` 与 `xl/sharedStrings.xml`；.mat 在没有 scipy 时无法解析，如实写入 `uncertainties` 并分析可读部分。材料要求按给定方案实际运行计算实验（如固定的数据划分与估计器）时，先运行并保存配置与原始输出，再解释；无法运行时写明原因，不编造结果。
2. **趋势**：对每个可分组序列给出方向（上升/下降/平台）、拐点或平台位置、变化幅度（相对或绝对）、样本数；点数不足时写"点数不足，不能判断趋势"。拐点结合原始读数判断，并写明依据的记录位置。
3. **异常点**：按样本/批次/通道/孔位/时间点定位，给出字段值、判定阈值和规则、与同序列正常范围的偏离，以及与对照或重复的偏离关系。不同水平的序列分别判定，不合并计算统计量；对齐的重复曲线或重复测量与相同位置的其他记录比较。阈值必须来自输入配置或明确写出的默认值；未超过阈值时写"未检出超阈值异常点"，不得写"数据无异常"。
4. **可能原因**：按证据强度排序；每条给出支持证据与排除证据。原因只能是假设，不能写成结论；相关不等于因果。无候选原因时写"待核实"，说明缺少哪些信息（原始记录、仪器日志、批次映射等）。
5. **复核步骤**：逐条可执行（回看原始文件/字段版本、核对阈值与位置、检查同批次/同通道对照、独立重复测量、核对样本编号），每条绑定证据来源。
6. **后续实验与实验方案**：针对局限给出建议（增加重复/批次、设置对照、补齐时间点、设计验证实验）。需要提出实验方案时写明假设、变量、对照、步骤、参数、资源和判读标准，并说明依据与风险、需要确认的事项（安全、伦理、设备可用性、专家确认）。输入没有提供的信息写"待确认"。方案是建议，不得写成已执行或可直接执行的事实；不得声称已经做了湿实验或重复实验。
7. **交付**：按 `output_contract` 给出结果；若契约要求 `result.json`，保留契约全部字段并加 `case_id`，`evidence` 指向本次实际使用的文件/字段/记录，`status` 取诚实状态（有记录被跳过时为 `partial`）。脚本辅助可用 `scripts\analyze_experiment.py`。

## 输出结构（result.json 默认）

```json
{
  "case_id": "...",
  "result": {
    "summary": "一句话结论与限制",
    "trends": [{"series": "...", "direction": "rise|fall|plateau|insufficient_points", "n": 0, "slope": 0.0, "evidence": "..."}],
    "anomalies": [{"record_id": "...", "series": "...", "x": 0, "y": 0, "deviation": 0, "z": 0, "stat_basis": "series|replicate_group|pooled", "rule": "...", "threshold": 0, "evidence": "..."}],
    "possible_causes": [{"cause": "...", "evidence_strength": "high|medium|low|insufficient", "support": "...", "exclude": "..."}],
    "verification_steps": [{"step": "...", "evidence_ref": "..."}],
    "next_steps": [{"step": "...", "rationale": "..."}],
    "experiment_plan": {"status": "proposed_not_executed", "hypotheses": [], "variables": [], "controls": [], "steps": [], "parameters": {}, "resources": [], "readout_criteria": [], "targets": [], "missing_inputs": []},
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
python -B tests\run_self_tests.py
```
