# 每案交稿清单

在当案的 `output_directory` 内写七个 UTF-8 文件。各案分开，保留输入和前序原件。JSON 顶层用对象，空集合写空数组。

| 文件 | 约定 |
| --- | --- |
| `terms.json` | `library_version` 和 `terms`。仅放本次收录项。 |
| `pending.json` | `terms`。每条写明证据缺口或争议、下一步最小补证需求。 |
| `sources.json` | `sources`。按入口登记来源 ID、作品 ID、题录、语言、版本、回查链接、阅读范围和所用原文。保留权利说明的关联。 |
| `evidence.json` | `evidence`。每个对象为一个条目对一个原文位置的引用。 |
| `changes.json` | `changes`。列出变更对象、操作、前值、后值、理由、证据和相关旧 ID。首次建库允许没有历史变化。 |
| `run-log.json` | 记模式、输入版本与摘要、开始结束时间及耗时、实际步骤与上限、模型与版本、工具、网络使用、读到及未读到的范围、异常、人工修订和限制。 |
| `summary.md` | 给编辑看的结论。含范围、两表计数、文献与入口各自数量、问题编号和去向、关键修改、局限及未完成事项。 |

## 逐条要求

两表共用字段 `term_id`、`zh`、`en`、`subfield`、`definition`、`usage_boundary`、`aliases`、`evidence_ids`、`status`、`status_reason`。ID 在两表间唯一，跨版尽量保留。收录用 `collected`，待补证用 `pending`。评阅意见另外记录。对无法核准的来件，只转录可见写法并标明待核，未知字段明确标为缺证。不得补造外文、释义或引文。

证据字段为 `evidence_id`、`term_id`、`source_id`、`excerpt_id`、`quote`、`locator`、`support_type`、`concept_note`。支持类型取 `term_usage`、`definition` 或 `bilingual_mapping`。关联同一摘录时须保留原字、语种和位置。解释中英联系时写明相互印证的片段和适用条件，不把两段拼接成一句。收录项需能返回两种语言的实际用例。无文献的便签只作线索，保留来件号，可无证据 ID。

每个来源保留 `source_id`、`work_id`、题录及 DOI 或报告号、URL、语言、阅读范围和 `excerpts`。每个摘录至少保留 `excerpt_id`、`quote`、`locator`。检查每条证据反向能定位同一个条目并可按入口回查。术语与证据要双向对应，不能跨来源借用摘录编号。

## 版本与回执

C02 列明每个问题的处理去向。C01 的逐项评阅和 C03 的逐请求回执写在 `summary.md` 或 `changes.json` 中，可按 ID 查找。变更用 `before` 和 `after` 保存原值与新值，标明版本、理由与证据。合并记录从哪个 ID 并到哪个 ID，转待补证也要能追溯。不改时给理由。不得只凭计数声称完成。

每案在 `raw/` 保留首次自动结果，可按原名保存，也可把七份原文连同文件名和 SHA-256 放进可按字节恢复的文本快照。若有人工改动，另记 `actor=human`、时间、对象、原因和前后值。结构校验和学术评阅分开报告。
