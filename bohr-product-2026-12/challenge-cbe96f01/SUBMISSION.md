# SUBMISSION

## 好任务

引用与事实核验题最容易被做浅：只核对"引用编号是否存在"，却不检查"引用是否支持结论"、"事实是否被来源支持"、"撤稿/缺失引用是否进了正文"；或者相反，没有来源就敢写"事实错误"。本 Skill 用判定枚举把两者分开：`factual_error` 必须附来源冲突片段；`compliance_issue` 处理引用不存在/撤稿；`insufficient_evidence` 处理引用存在但不支持或结论无引用；`partial_support` 处理结论超出引文支持范围；`unverifiable` 处理缺材料待复核。每条结论的引用支持关系还按完整、部分、不支持、无法判定四类逐条记录。

## 好作品

- `SKILL.md`：六类覆盖（事实/引用支持/方法/统计/论证/规范）、判定阈值、支持关系四分、result.json 默认结构与诚实边界。
- `scripts/check_citations.py`：确定性检查引用存在、撤稿/更正（`erratum`）、带原文摘录的来源支持/部分支持/矛盾、无引用支撑；无 `quote` 的来源片段不直接触发事实错误或完整支持，而标 `unverifiable` 并记入 `uncertainties`；输出按严重度排序的 findings，并给每条 claim 标注支持关系；`dimensions_checked` 与 `checks_performed` 只列用现有材料实际做过的检查（仅凭 claim 类型标签不算检查；`n_reviewed=0` 时不虚报脚本检查维度；未检查的类别连同原因列入 `dimensions_not_checked`；Agent 通读审过的问题类经 `dimension_reviews` 记录依据后计入）；缺来源材料时 `status=partial`。
- `validate_output.py`：校验 quote 原样存在于输入文本、位置字段完整且 `char_offset` 与 `text` 切片逐字符吻合、`factual_error` 与 `partial_support` 必须带 `source_id` 与 `quote` 且与输入 `sources` 一致、`unverifiable` 不允许 `support_level=full`、`support_level` 取值与统计一致、`coverage.n_findings` 与 findings 一致、case_id 匹配、空 claims 时不允许 success/findings 或无依据的已检查维度、没有任何可检查维度时不允许 success、`dimensions_checked` 只含六类名称且与未检查清单互补、审读记录必须对应已检查类别。
- `references/severity-rules.md`：判定、支持关系、严重度、类型映射与示例。
- 对抗夹具：无句子 claim 跳过并记不确定性、未知 claim_type 降级处理不崩溃、非裸对象/非 UTF-8 输入给退出码。

## 好效果

- 自测：`python -B -X utf8 tests/run_self_tests.py` → **49/49 通过**。
- 公开合成示例：4 条 claim → 6 条发现（C1 来源矛盾 → `factual_error/high`；C2 引用不支撑 → `insufficient_evidence`；C3 撤稿 → `compliance_issue/high` + 无支持片段；C4 引用 R9 不存在 → `compliance_issue/high` + 无支持片段）；支持关系统计为完整 0、部分 0、不支持 4、无法判定 0；位置偏移与原文逐条可回溯；校验器 `RESULT: VALID (0 errors, 0 warnings)`。示例只实际检查了事实、引用支持、学术规范（撤稿标记）三类，`dimensions_checked` 如实只列这三类，方法/统计/论证连同原因列入 `dimensions_not_checked`。
- 部分支持与不支持分开：给结论配一条"部分支持"的来源后，输出 `partial_support` 且不再输出"证据不足"；给结论配完整支持的来源后，该结论不再产生问题条目并计入"完整支持"；同时配完整支持与部分支持的来源时仍记完整支持；同时配完整支持/部分支持与矛盾的来源时记为无法判定并标 `unverifiable`，不直接判事实错误；缺少原文摘录（`quote`）的来源拒绝直接判定，标 `unverifiable` 并记入 `uncertainties`。
- 未提供来源材料时：状态为 `partial`，`dimensions_checked` 不含"事实核验"，相关条目标为无法判定，不出现 `factual_error`；即使 claim 带方法/统计类型标签，也不把这两类写进 `dimensions_checked`；在输入的 `dimension_reviews` 里记录审读依据的类别才计入；无引用且未审读的方法类 claim 诚实标为 `unverifiable`。
- 校验器拒绝 22 类伪造/残缺输出（无 quote 的事实错误、原文不在文本、位置残缺、`char_offset` 偏移不匹配、存在原文却写 `char_offset=-1`、空证据、计数不一致、case_id 不符、非法支持关系取值、`unverifiable` 错标 `support_level=full`、部分支持无来源片段、无检查维度却报 success、空 claims 虚报已检查维度、伪造来源 `quote`、支持关系统计不符、维度名超出六类、已检查与未检查清单重叠、审读记录与已检查类别不符等）。
