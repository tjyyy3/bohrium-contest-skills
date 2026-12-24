# Experiment feasibility review skill

## 好任务
实验方案在纸面上常常“技术合理”，但设备、材料、排期、样本、伦理审批和参数容差往往分散在方案、设备清单和审批记录中。很多 Agent 只评技术路线，把“未写明”当成“已满足”。本题要求对具体方案逐条核对七类可行性约束，并给出可执行的条件和证据定位，这直接影响课题组能否开工。

## 好作品
`SKILL.md` 给出七类检查清单和证据标准；`scripts/run_feasibility.py` 读取实际 `/input` 文件，输出 `review_matrix.csv/json`、`review.md` 与 `result.json`。每条检查带来源、行号、原文片段、状态（covered/partial/missing）、缺口和人工确认项；未写明的设备/审批/时间不会被假定满足。调用方式：
`python -B scripts/run_feasibility.py --input /input --output /app/output`。
脚本依赖 numpy/pandas（`scripts/sci_core.py` 顶层导入；评测环境 scientific-python 已提供），PDF/Excel 读取器为可选；也支持由主 Agent 直接阅读原文后按模板整理。

## 好效果
已用合成夹具验证：完整方案能识别七类；缺失设备、只有“TBD”的伦理/时间、参数越界和坏输入都明确降级，不编造结论；空输入输出 `input_error`。示例见 `examples/`（合成示例，不是正式案例）。与直接让基础 Agent 写审查意见相比，本作品的增益在于固定七类检查、原文行级证据、资源对照和未满足项的显式清单；正式质量增益需平台固定案例对照确认。
