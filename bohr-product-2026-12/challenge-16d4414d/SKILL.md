---
name: paper-logic-audit
description: 对一篇论文或科研材料的全文做“逻辑与论证审查”：依据输入 case.json 的 output_contract 逐字段输出结构化结果（带原文位置、类型、严重度、可执行修改建议的 findings，以及 claims、sources、uncertainties、change_records 和诚实 status）；当用户要求审查论文的论点—证据对齐、结论强度、相关/因果混用、引用支持、方法设计、统计报告、章节衔接或学术规范时使用。
---

# paper-logic-audit：论文逻辑与论证审查

## 1. 何时使用

- 用户给出一篇论文/摘要/稿件文本（`case.json` 的正文材料、PDF、md、txt、docx），要求发现**逻辑与论证**问题并给出证据与修改建议时。
- 需要输出**可复核**的问题清单：每条问题必须能回到原文某一句（给出 `sentence_id`、`quote`、`char_start/char_end`），附 `type`、`severity`、`reason`、`suggestion`、`needs_review`。
- 不适用：文字润色、语言表达、查重/学术不端判定、参考文献**格式**规范、原始数据重分析/统计复算、投稿选刊。这些请求应拒绝或说明范围（仍可输出 JSON，但对应项目写明 `not_checked`）。

## 2. 输入

- `/input/case.json`：至少含 `case_id`（或 `id`/`task_id`）；通常含 `materials`（正文/附件路径，可为内联文本）；`output_contract`（dict/list/str，规定最终输出必须包含的字段）；可有 `task`/`task.md` 说明与 `paper_text` 等内联正文。
- 同目录其它文件（论文正文、PDF、附录、`task.md`）都是事实依据；**先读真实文件**，不要依据文件名或领域标签猜内容。
- 输出目录：`/app/output`（或用户指定目录）。

## 3. 一键运行（推荐）

脚本为纯标准库 Python 3（PDF 解析可选 PyMuPDF），位于本 Skill 的 `scripts/`：

```bash
python -B -X utf8 scripts/argument_audit.py inspect --input /input/case.json --input-dir /input --out /app/output/inspect.json
python -B -X utf8 scripts/argument_audit.py review  --input /input/case.json --input-dir /input --outdir /app/output
python -B -X utf8 scripts/validate_output.py --input /input/case.json --input-dir /input --result /app/output/result.json
```

- `review` 写出 `result.json`（主交付）、`paper_structure.json`、`claims.json`（逐条主张）、`audit_report.json`（可读报告）。
- `validate_output.py` 退出码 0=PASS、1=校验失败、2=输入无法读取；除契约/原文偏移外，还检查 result 与顶层镜像、coverage、真实 sources、change_records、claim 枚举与 finding 引用；失败时先按报告修 `result.json` 再交付。
- 若环境不允许执行脚本，按第 4–6 节的规则人工完成同样结构的 `result.json`，并把 `status` 设为 `partial`、在 `uncertainties` 写明“未运行本地脚本”。

## 4. 输出契约（必须遵守）

`result.json` **顶层必须包含 `output_contract` 列出的全部字段**（支持 dict 键、list 元素、JSON 字符串/key=value 三种形状；字段名可能含 `case_id/status/result/findings/claims/sources/uncertainties/change_records` 及任意自定义字段）：

| 字段 | 值 |
|-|-|
| `case_id` | 输入标识（回显 case.json 的 case_id） |
| `status` | `answered`（正常完成）/ `partial`（只完成部分，需说明）/ `insufficient_evidence`（材料不足或无法读取，不编造）/ `input_error`（case.json 非法或顶层非对象） |
| `result` | 审查报告对象：`summary`、`findings`、`claims`、`review_status`、`coverage`、`limits` |
| `claims` | 主张清单（`claim_id/sentence_id/section_id/char_start/char_end/quote/type/attribution/causal/strong/hedged`） |
| `findings` | 问题清单（见第 5 节） |
| `sources` | 实际读取的材料及方法（material_id/path/kind/char_length/parse_method） |
| `uncertainties` | 待复核/边界（kind: `scope_limits` / `material_unreadable` / `input_warning` / `output_contract_field_unbound` …） |
| `change_records` | 运行记录（工具版本、输入哈希、生成时间、参数、是否使用了回退/样例） |
| 其它契约字段 | 若无法从材料得出真实值：给 `null` 并在 `uncertainties` 记 `output_contract_field_unbound`，同时 `status=partial`；禁止假填或伪造 |

`status` 规则：`input_error` 优先；无任何可读正文 → `insufficient_evidence`；有材料但部分不可读、契约字段未绑定或契约缺失 → `partial`；全部完成 → `answered`。`output_contract` 缺失时仍输出基础字段并标 `partial`。

## 5. 审查规则与严重度

```json
{
  "finding_id": "F1",
  "facet": "argument_chain | evidence_support | cross_section | method_design | statistics_report | citation | academic_norm",
  "type": "fact_error | evidence_insufficient | norm_issue | suggestion",
  "severity": "critical | major | minor | suggestion",
  "kind": "causal_overreach | novelty_or_strength_unsupported | sample_size_mismatch | metric_value_mismatch | promise_not_delivered | citation_reference_missing | reproducibility_info_missing | standard_section_missing | …",
  "location": {"section_id": "S2", "paragraph_id": "P3", "sentence_id": "S6", "quote": "原文一句", "char_start": 148, "char_end": 181},
  "reason": "为什么这是问题（可复核的判断依据）",
  "suggestion": "改哪一句/补什么证据/把哪个结论降到什么强度",
  "needs_review": false,
  "evidence": [{"material_id": "paper", "quote": "支持判断的原文"}],
  "claim_id": "C2"
}
```

- **规则 1 相关≠因果**：方法/结果命中观察性设计（横断面、问卷、队列、回顾性、病例对照）且无随机/干预/实验线索，而作者主张用因果表述 → `causal_overreach`（摘要/结论/讨论 `major`；其余 `minor`）。随机对照/干预/实验设计不报此项；假设句、引用他人观点（含 `et al.` 引文不误拆句）、局限性否定声明（`cannot prove`/`无法证明`）不报（`attribution` 区分 `author/cited_source/hypothesis`）。`whether`、中文“是否/有无/能否”等疑问从句，`if` 的研究或不确定语境，以及中文“吗”问句只表示待检验问题，不算作者因果断言，无需前置研究动词白名单；句首让步从句 `Whether ..., <main clause>`（无论是否带 `or not`）及 `Regardless of whether ..., <main clause>` 仅屏蔽到主句前逗号，同句在 `found/shows/结果显示` 等断言边界后另有真实因果结论时仍须报告，`if` 条件句中的因果结论也不屏蔽。
- **规则 2 强度无撑**：`首次/唯一/证明/证实/prove/first to/only` 等强断言而正文无引用 → `novelty_or_strength_unsupported`（`evidence_insufficient`）；有引用则记 `uncertainties`（离线无法核被引文献内容），不判为错误。
- **规则 3 承诺—交付**：引言/摘要中的目的句（旨在/考察/探究）承诺的对象词或机制词（中介/机制/路径）在方法+结果中完全未出现 → `promise_not_delivered`（`minor`，`needs_review=true`，可能为同义表述）。
- **规则 4 数值一致**：摘要/引言 vs 结果+结论的样本数无交集 → `sample_size_mismatch`（`fact_error`，`major`）；同一指标（准确率/灵敏度/AUC 等）取值不同 → `metric_value_mismatch`（`fact_error`，`major`）。
- **规则 5 引用**：`[n]` 引用在参考文献编号中缺失 → `citation_reference_missing`（`fact_error`，`minor`）；整篇无参考文献章节 → `norm_issue` `minor` 且 `needs_review=true`。
- **规则 6 统计报告**：方法+结果有正文却无样本量、统计方法、p 值/置信区间等任一关键报告 → `reproducibility_info_missing`（`norm_issue`，`minor`，`needs_review=true`）。
- **规则 7 章节完整**：有标题结构却缺摘要/方法/结果 → `standard_section_missing`（`norm_issue`，`minor`，`needs_review=true`）。
- **禁止**：只给章节名定位；把对照组合法差异、明确假设、转述他人观点当作者错误；所有问题标同一严重度；写“建议加强逻辑”这类不可执行建议；材料缺失时编造内容；长文截断后宣称全文完成（本工具逐段处理全部句子）。
- 每条 finding 的 `quote` 必须等于 `char_start:char_end` 的原文子串，且 `needs_review` 问题只标“待复核”，不标 `fact_error`。

## 6. 异常与限制

- `case.json` 非法 JSON / 顶层非 dict：`review` 仍写出 `status=input_error` 的 `result.json`（不抛 traceback）；`--strict` 时退出码 2。
- 材料缺失/无法读取：`status=insufficient_evidence`（若部分可读则 `partial`），`uncertainties` 记 `material_unreadable`，不补造 findings。
- PDF：使用 PyMuPDF 提取文本；未安装或缺文本层（扫描件）→ 记不可读并降级状态。
- 离线：不联网核对被引文献、不复算统计量、不查重、不做语言润色；长文按全文解析，不截断。
- 输出字段若题目 `output_contract` 与上表冲突，以 `output_contract` 为准；未知字段填 `null` 并标 `partial`。
- 示例输出见 `examples/example_result.json`（**明确标注为示例，非正式案例结果**）。

## 7. 自查

```bash
python -B -X utf8 tests/run_self_tests.py   # 期望 PASSED=127 FAILED=0
```
