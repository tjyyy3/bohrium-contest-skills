# paper-logic-audit（论文逻辑与论证审查）使用说明

最小可运行 Skill：纯文本/Python，无第三方硬依赖（PDF 需可选 PyMuPDF）。脚本读取 `/input/case.json` 与真实论文文件，输出带原文定位、类型、严重度与修改建议的结构化审查结果。

## 目录

```
SKILL.md                     Skill 入口（frontmatter: name/description；规则与输出契约）
README.md                    本说明
SUBMISSION.md                三节说明：好任务/好作品/好效果
scripts/argument_audit.py    主工具：inspect / review / validate（版本 1.1.0）
scripts/validate_output.py   结果校验器（退出码 0/1/2）
examples/example_paper.md    自造对抗论文夹具（中文）
examples/example_case.json   示例输入 case（8 字段 output_contract）
examples/example_result.json 示例输出（已标注为示例，非正式案例结果）
tests/run_self_tests.py      自测（127 项检查，含目的句、句首 Whether 让步与 validator 负向回归）
```

## 快速开始

```bash
python -B -X utf8 scripts/argument_audit.py inspect --input examples/example_case.json --input-dir examples --out out/inspect.json
python -B -X utf8 scripts/argument_audit.py review  --input examples/example_case.json --input-dir examples --outdir out
python -B -X utf8 scripts/validate_output.py --input examples/example_case.json --input-dir examples --result out/result.json
python -B -X utf8 tests/run_self_tests.py
```

- 输入：至少 `case.json`（`case_id` + `materials` 或内联 `paper_text`）；同目录材料文件；`output_contract` 可选但强烈建议提供。
- 输出：`result.json`（顶层保留 `output_contract` 列出的全部字段 + `case_id`，并含 `status/sources/uncertainties/change_records/review_status`），以及 `paper_structure.json`、`claims.json`、`audit_report.json`。
- 状态：`answered` / `partial` / `insufficient_evidence` / `input_error`；材料缺失、契约缺失或字段未绑定绝不假 `answered`。
- 契约形状：`output_contract` 支持 dict 键、list 元素、JSON 字符串或 `key=value` 文本。未知字段输出 `null`、记入 `output_contract_unbound`，`status=partial`。

## 字段速览

顶层：`case_id, status, result, claims, findings, sources, uncertainties, change_records, coverage, review_status, limits, summary, output_contract_fields, output_contract_unbound`（+ 每个契约字段）。

- `findings[]`：`finding_id, facet, type(fact_error|evidence_insufficient|norm_issue|suggestion), severity(critical|major|minor|suggestion), kind, location{section_id,paragraph_id,sentence_id,quote,char_start,char_end}, reason, suggestion, needs_review, evidence[], claim_id`。
- `claims[]`：`claim_id, sentence_id, section_id, paragraph_id, char_start, char_end, quote, type(aim_claim|result_claim|causal_claim|novelty_or_strong_claim|assertion|hypothesis|cited_source_summary), attribution(author|cited_source|hypothesis), causal, strong, hedged, citations, cue`。
- `sources[]`：`material_id, path, kind, char_length, parse_method, notes`。
- `uncertainties[]`：`kind, detail, sentence_id`。
- `coverage[]`：7 项检查（fact_verification / citation_support / method_design / statistics_report / argument_chain / academic_norm / cross_section）的 `status`（checked/partially_checked/not_checked）与 `method`。

## 方法（可复核）

1. 读取 `case.json` 与材料（md/txt/json/csv/html/pdf/docx 可选）；自动目录扫描跳过 `result/audit/claims/paper_structure/structure/inspect/validation_report` 等生成物，显式声明的合法 JSON 材料仍保留。
2. 结构化分章节—段落—句子，记录每个句子的稳定 ID 与全文偏移；无标题文本记为 `full_text`，不截断。
3. 抽取主张并区分作者主张、引用他人观点（含 `et al.` 引文保留整句）、假设情形与局限性否定声明（规则见 SKILL.md 第 5 节）；`whether`、中文“是否/有无/能否”等疑问从句、`if` 的研究或不确定语境，以及中文“吗”问句不当作因果断言，无需前置研究动词白名单；句首让步从句 `Whether ..., <main clause>`（无论是否带 `or not`）在主句前逗号处截断屏蔽，同句另有 `found/shows/结果显示` 的真实因果结论仍保留，`if` 条件句中的因果结论也不屏蔽。
4. 规则审查：因果越界、强度无撑、承诺—交付、样本量/指标数值不一致、引用—参考文献缺失、统计报告缺失、章节缺失；每条 finding 强制回填原文 `quote` 与偏移。
5. 逐字段填充 `output_contract`；不可得的字段 `null` + 待复核状态。
6. 写出结果并用 `validate_output.py` 复核（result 对象与顶层镜像一致、7 项 coverage、sources 与实际材料一致、change_records 完整、claim/finding 枚举和原文偏移一致、契约字段齐全、answered 不得有未解释的空字段）。

## 适用与限制

适用：中英文论文/摘要/报告的逻辑、论证、方法与跨章节一致性审查。
限制：离线不核对被引文献真实内容、不复算统计、不查重、不做语言润色；扫描版 PDF 无文本层需先 OCR（工具会标 `insufficient_evidence`）；单篇文本过长时性能线性（实测 400 句夹具正常）。
维护：版本 1.1.0；新增规则先在 `tests/run_self_tests.py` 加对抗夹具，再改 `argument_audit.py`，最后同步 SKILL.md/README；自测须 `FAILED=0`。
