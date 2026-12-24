# Literature data cleaning and standardization

## 好任务
文献抽取表常带有多篇论文/多个实验的行；列名、单位、缺失记号、重复抽取和来源上下文交错。直接清洗容易把不同条件错并，或把“未知单位/未测”改成数值。本题要求端到端清洗，同时保留行身份、原值、规则编号和来源，能逐条复核。

## 好作品
`SKILL.md` 定义清洗边界与追溯要求；`scripts/run_cleaning.py` 以规则驱动清洗：保留原值快照，应用字段映射、单位换算、缺失/越界/重复检测，输出可统计表、行级审计、问题清单、质量报告和绑定输出契约的 `result.json`。缺失/无效值不插补，未知单位不猜测，重复只输出合并建议；每个改动可沿规则编号回到源行。调用：
`python -B scripts/run_cleaning.py --input /input --output /app/output`。
脚本依赖 numpy/pandas（`scripts/sci_core.py` 与 `scripts/run_cleaning.py` 顶层导入，见 `requirements.txt`；评测环境 scientific-python 已提供），openpyxl 为可选 xlsx 读取器。

## 好效果
合成夹具（含 °F→°C 换算、mg/L 单位文本去除、缺失/低于检出限、重复键、MAD 离群标记）验证：清洗后 6 行（原 7 行）、1 条重复移除、`tables/field_issues.csv` 记录 6 条字段问题（temp_F 离群标记与单位换算、yield_g_m2 缺失、concentration_mg_L 低于检出限与格式归一、sample_id 重复），单位换算逐值回算 7/7 通过且原始快照可复核；空/坏输入以 `failed` 结束并给出原因，不产生伪数据。示例为合成示例，不是正式案例；正式质量增益以平台固定案例对照为准。
