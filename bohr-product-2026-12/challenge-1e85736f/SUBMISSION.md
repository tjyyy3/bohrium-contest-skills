# challenge-1e85736f · 最新文献发现与追踪 — 提交说明

## 一、好任务：我们理解的任务与交付目标

- 任务：为「最新文献发现与追踪」构建最小可验证 Skill —— 在给定订阅/主题、时间窗、
  多来源记录与上一期快照的输入上，**发现本期真正新增的文献**，区分版本更新、更正、
  撤稿、延迟入库旧文、重复记录与无关记录；给出**带字段级证据**的提醒；并输出可续接
  的下一期快照（幂等），全程如实标注缺口/不确定性/状态。
- 交付物（本包）：`SKILL.md`、`README.md`、`SUBMISSION.md`（本文件）、
  `scripts/lit_track.py`、`scripts/validate_output.py`、`examples/case-example.json`、
  `examples/example-result.json`（EXAMPLE ONLY）、`tests/run_self_tests.py`。
- 硬约束落实：纯文本 UTF-8 无 BOM；无 `__pycache__`/`.git`/二进制/符号链接；
  文件数与体量远低于题面限制（≤50 文件、单文件 ≤500KB、总 ≤2MB）；不联网、不依赖
  第三方包；不编造全文/引用/状态；不声称已发送提醒。
- 契约对齐：保留 `output_contract` 全部字段（dict/list/文本形状均支持），无法绑定
  字段输出 `null` 并降为 `partial`，绝不假 `answered`；保留 `case_id`；诚实
  `answered|partial|insufficient_evidence|input_error` 状态与缺口说明。

## 二、好作品：为什么这个 Skill 可靠

- **入口明确**：`python3 scripts/lit_track.py track --input /input/case.json --outdir
  /app/output` 产出 `/app/output/result.json`；`validate_output.py` 可独立复核；
  `tests/run_self_tests.py` 25 组本地自测（公开自造示例 + 24 组对抗夹具）全部通过。
- **判定有据**：窗口右开与边界时区换算、`YYYY-MM` 精度与仅 `YYYY` 的保守处理、
  延迟入库旧文识别；日期缺失/非法、窗口缺失/非法、材料缺失/不可解析、受限来源均
  写入 `gaps`/`uncertainties` 并降级状态。
- **去重与版本链可解释**：DOI/arXiv/PMID/PMCID 归一化（大小写、前缀、版本后缀）；
  支持 `alerts.dedupe=false` 显式关闭跨记录合并；同标题不同强标识符不强行合并并列为疑似重复；
  预印本→正式发表及显式版本号递增（`v1 -> v2`）走 `version_update`；
  撤稿/更正优先提醒并抑制同链正文普通提醒；`next_snapshot` 续接后幂等（不重复提醒）。
- **提醒规则透明**：`max_per_window` 按优先级截断，超限与关闭类型均写入
  `suppressed` 并带原因（`alert_limit`、`*_disabled`）。
- **诚实边界**：每条发现/提醒带 `record_ids`、`evidence`（record_id/field/quote）、
  `matched_terms`、`matched_queries`；离线 `delivery.sent=false`；不声称联网检索。
- **健壮性**：非法 JSON、顶层非对象、缺 `case_id` 返回 `input_error` + 退出码 2 +
  清晰 `errors`，不抛 traceback；材料支持 JSON/JSONL/CSV；`record_id` 重复自动改名并
  警告；`output_contract` 未绑定字段置 `null` 且 `partial`。
- **校验器自洽**：校验顶层与 `result`、`counts` 与列表、证据/claims 对应、快照结构；
  `--strict` 把 warning 当 error；在自测 T20 对篡改结果（改计数、清空提醒、
  伪造 `delivery.sent=true`）均能判不通过。

## 三、好效果：证据与效果声明（如实）

- **本地自测**：`python -B -X utf8 tests/run_self_tests.py` → `SUMMARY passed=25 failed=0 total=25`；
  覆盖示例端到端（`answered`，7 记录→5 链→2 新发现+1 撤稿，3 条提醒，3 条抑制）、
  时区边界、英文月份日期与右闭日期终点、延迟入库、日期精度、撤稿/更正目标未知与证据绑定、
  上限与类型开关、`rules.dedupe=false` 开关、版本号 `v1→v2` 递增与同链抑制、快照幂等、
  契约三形状与大小写/camelCase 绑定/未绑定字段、非法输入、相关性证据、受限来源与材料缺口、同标题冲突、
  空记录/缺窗口、材料文件（含文本快照）、重复 record_id、窗口日期非法、校验器对抗篡改与重复 chain_id 拒绝。
- **示例产物校验**：`python -B -X utf8 scripts/validate_output.py --result
  examples/example-result.json --input examples/case-example.json --strict` →
  `valid=true`，checks=335，errors=[]，warnings=[]。
- **样例结果**（自造示例，EXAMPLE ONLY，非平台正式案例）：`case_id=example-track-001`；
  `status=answered`；`notifications=3`（1 撤稿 + 2 新发现）；`suppressed=3`
  （`late_indexed_old`、`not_relevant`、`superseded_by_retraction`）；
  `duplicate_records=1`；各条均带 record_id 与字段级证据，可按
  `examples/example-result.json` 复核。
- **缺口/未验证项（如实）**：
  1. 本地只有题面（task.md）与 challenge/config JSON，**没有平台公开案例与真实数据库
     快照**；未在任何官方案例上运行，不宣称真实检索效果或数据库覆盖完整性。
  2. 不联网、不抓取外部 API，仅处理输入与材料；相关性为词项/短语/OR 组匹配，
     `NOT` 语义未实现（记 `query_not_unsupported`）。
  3. 未取得平台输出契约的官方样例（若官方要求固定字段名/形状，本工具按输入
     `output_contract` 提取并保留；未出现于契约的字段不会凭空添加）。
  4. 版本/撤稿识别为规则法，依赖输入的 type/version/venue/relations 字段；输入缺字段
     时保守处理并标注不确定性。
  5. `validate_output.py` 是本地自洽校验，不是平台 grader；`examples/` 与 25 组自测
     均为自造夹具（`EXAMPLE ONLY`）。
