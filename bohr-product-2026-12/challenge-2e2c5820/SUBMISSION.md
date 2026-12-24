# Experiment feasibility review skill

## 好任务
实验方案在纸面上常常“技术合理”，但设备、材料、排期、样本、伦理审批、有限参数域和成本/货期约束往往分散在方案版本、设备清单、采购/排期合同和审批记录中。很多 Agent 只评技术路线，把“未写明”或“待审批”当成“已满足”，甚至把多个候选版本条件混在一起。本题要求对具体方案及候选版本逐条核对七类可行性约束，进行真实工期/费用/参数域算术核验，并给出可执行的条件、阻塞项和原文证据定位。

## 好作品
`SKILL.md` 定义七类检查清单、版本隔离、四态资源核验、算术与参数域校验及诚实边界；`scripts/run_feasibility.py` 读取实际 `/input` 文件，输出 `review_matrix.csv/json`、`review.md` 与 `result.json`，并在落盘后通过 `sci_core.validate_result_basic` 与域内规则完成统一后验校验。核心能力包括：
- 七类约束行级定位与 `covered`/`partial`/`missing` 判定（`TBD`/`pending`/`未说明` 不判为满足）；
- 四态资源对照（`已具备`/`可外协`/`需采购`/`不具备`，未查到单列 `未在供给文本中查到`）；
- 多版本候选方案独立评审与横向对比（`version_reviews` / `version_comparison`）；
- 分步时长、采购/排期等待、费用预算与有限参数域实算，识别内部时间自相矛盾与越界参数；
- 规划场景边界声明（规划假设不冒充真实实验室能力、供应商报价、已获批文或实测结果）。
调用方式：`python -B scripts/run_feasibility.py --input /input --output /app/output`。脚本依赖 `numpy`/`pandas`（`scripts/sci_core.py` 顶层导入；评测环境 `scientific-python` 已提供），PDF/Excel 读取器为可选。

## 好效果
已通过合成夹具自测（`python -B -X utf8 scripts/selftest.py`）：覆盖完整方案（含待审批伦理条件识别为 `conditionally_feasible`）、缺类降级、仅 TBD 降级、损坏 JSON（含同时存在 `task.md` 的情形）报错 `input_error`、空输入报错、3 版本候选方案独立评审与最优推荐、时间自相矛盾与未读图片告警。示例见 `examples/`（纯合成示例，不是正式案例）。与直接让基础 Agent 写审查意见相比，增益在于固定七类检查、版本不串扰、可复核算术与行级证据；正式评测增益以平台固定案例对照结果为准。
