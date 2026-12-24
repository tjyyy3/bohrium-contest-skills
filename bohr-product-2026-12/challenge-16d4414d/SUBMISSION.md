# 提交说明（challenge-16d4414d 论文逻辑与论证审查）

## 好任务

论文评审里最难查的不是错别字，而是“主张—证据”断裂：相关设计写成因果结论、引言承诺的机制分析结果章节没有交付、摘要与结果的样本量/指标数值对不上、强断言没有引用、引用编号在参考文献里不存在。基础 Agent 往往给通读感想或只定位到章节名，无法复核。本作品把这类高频、可检查的逻辑审查做成可复跑的 Skill：每条问题都回到原文某一句（稳定 ID + quote + 字符偏移），给出类型、严重度、判断依据和可执行的修改建议，并区分事实错误、证据不足、规范问题与建议性意见；对无法确认项标 `needs_review`，不补造结论。

## 好作品

- **入口与文件**：`SKILL.md`（name/description frontmatter + 规则与输出契约）、`scripts/argument_audit.py`（inspect/review/validate）、`scripts/validate_output.py`、`README.md`、`tests/run_self_tests.py`、`examples/`（自造夹具与**已标注为示例**的示意输出）。
- **运行流程**：读取 `/input/case.json` 与真实论文文件（自动扫描排除生成物）→ 分章节/段落/句子并记录字符偏移 → 抽取主张（区分作者主张、研究疑问、引用他人观点、假设情形）→ 规则审查（因果越界、强度无撑、承诺—交付、样本量/指标不一致、引用缺失、统计报告缺失、章节缺失）→ 按 `output_contract` 逐字段填充 → `validate_output.py` 校验（quote 必须等于原文偏移子串、枚举合法、契约字段齐全，并核对 result 镜像、7 项 coverage、真实 sources、change_records、claim 偏移及 finding 引用）。
- **输出契约**：顶层保留 `output_contract` 全部字段（dict/list/字符串三种形状均支持）+ `case_id` + 诚实 `status`（`answered/partial/insufficient_evidence/input_error`）+ `sources/uncertainties/change_records/review_status/coverage`；未知或材料无法得出的契约字段输出 `null`、记入 `output_contract_unbound` 且 `status=partial`，绝不假 `answered`。
- **异常处理**：非法 JSON / 顶层列表 → `status=input_error`（不抛 traceback；`--strict` 退出码 2）；材料缺失 → `insufficient_evidence`；部分不可读/契约缺失 → `partial`；长文按全文逐句处理不截断（400 句夹具验证）。
- **适用条件与限制**：离线，不联网核对被引文献、不复算统计、不查重、不做文字润色；扫描版 PDF 无文本层会标不可读；纯中文与英文论文均支持。

## 好效果

- **本地可复现证据**：`python -B -X utf8 tests/run_self_tests.py` 通过 **127 项检查、0 失败**（17 组自造对抗夹具与负向校验矩阵）：
  - 对抗论文（横断面设计 + 因果结论 + 首次证实 + 120 vs 118 + 准确率 85 vs 70 + 引用 [3] 缺失 + 承诺“教师支持的中介作用”未交付）命中 9 条 findings/7 条 claims，所有 quote 与字符偏移逐字一致；
  - 中英文目的/疑问句零因果误报，句首让步不漏检：覆盖研究动词 + whether/if、句首 whether、remains unclear/is unknown/is uncertain/has not been answered、asked/addresses、中文“是否/有无/能否”与“吗”问句，以及 `Whether ..., <main clause>`（无 `or not`）与 `Regardless of whether ..., <main clause>` 主句因果越界阳性检出；`cannot prove`/`无法证明` 局限性声明与 `Smith et al.` 引文不误报；建议文本无 `%s` 残留；
  - 自动目录扫描跳过 result/audit/claims/structure 等生成物但保留显式材料；单一 JSON 材料正常入选主文本；范围引用 `[1-3]` 精确定位并排除参考文献内 `[12]`；等价数值精度（0.85 vs 0.850）不误报；9 类损坏结果（空 result、镜像、coverage、source、change_records、claim 枚举/偏移、finding 引用、布尔偏移）均被 validator 以 rc=1 拦截；
  - 英文论文 + list 形状 output_contract（含未绑定字段）→ `partial`，未绑定字段 `null` 且记录，validator 通过；
  - 随机对照试验不误报 causal_overreach（0 findings）；缺材料 → `insufficient_evidence` 且无编造；非法 JSON / 顶层列表 → `input_error` 无 traceback；无契约 → `partial`；未知契约字段 → `null` + `unbound`；400 句长文 claims=400 不截断；篡改 quote 被 validator 拦截（退出码 1）。
- **官方对照**：本机只拿到本题题面（`task.md`），未下载到平台固定 3 个案例与白板结果，因此**没有可核验的官方对比数据**，不宣称相对基础 Agent 的质量/效率增益数值；该对照由平台生成，本提交只声明本地自测通过项与失败边界。
