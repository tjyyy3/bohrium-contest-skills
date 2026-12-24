# 提交说明（challenge-bace1c46：文献研究质量评价）

## 好任务

科研文献数量持续增长，研究者和辅助 Agent 在拿到检索结果或待评文献时，常面临两个真实痛点：
1. **泛化评价不可复核**：基础 Agent 往往复述摘要并给出“研究设计合理、样本量适中”等笼统结论，既不对应具体研究设计应有的检查点，也不标明原文句子或表格位置，第二个人无法按记录逐条回溯核对。
2. **缺证据补造与语料边界混淆**：当文献仅有摘要、全文受限、PDF 扫描不可读、增量导入尚未完成或不同数据源（如 Crossref 与 EuropePMC）元数据存在冲突时，通用模型容易补齐看似合理的判断，或把本地未拉取的外部引用误当作已核验全文，带来严重的幻觉与误判风险。

围绕“文献研究质量评价”与“可追溯科研检索筛选”构建可复用 Skill，把判断拆解为“维度—判断—证据—等级”结构化记录，并显式处理缺证据弃权、偏倚分级和增量状态边界，具有直接的科研审计价值。

## 好作品

本作品（`/skills/weekly-skill`）提供一套纯 Python 3 标准库优先（PDF 解析自动适配运行环境中的 `pymupdf`/`pypdf`/`pdfplumber`/`pdftotext`）的离线证据锚定质量评价与本地语料筛选流程，包含核心入口 `SKILL.md`、5 类研究设计量表 `scales/quality_scales.json`、复核模板 `templates/appraisal_template.json` 及 4 个模块化脚本：

- **第一步：语料摄取与证据预定位（`scripts/intake_corpus.py`）**
  - 兼容读取 `/input/case.json`、`task.md` 及 `/input` 下的 PDF、Crossref/EuropePMC/出版商 JSON、保留引用图、增量导入状态清单、文本与表格文件。
  - 执行本地 BM25 相关性筛选、DOI/PMID/标题去重与元数据冲突检测、保留引用图构建（区分语料内已解析节点与未拉取外部引用 `external_unfetched`）。
  - 依据 `scales/quality_scales.json` 自动识别研究类型（`rct`、`observational`、`systematic_review`、`diagnostic_benchmark`、`general_empirical`），覆盖**研究设计、证据充分性、偏倚风险、报告完整性**四类维度，并在正文句子与表格行粒度预定位候选原句。
  - 生成 `/app/work/intake_bundle.json` 与对齐 `output_contract` 的 `/app/work/draft_result.json`。
- **第二步：Agent 核验定级与严格校验（`scripts/validate_output.py`）**
  - Agent 基于原文上下文核验每条检查点，按四级偏倚分类（`明确存在` / `可能存在` / `未见迹象` / `证据不足`）给出可解释汇总等级，并将分歧与待裁决项写入 `review_adjudication`。
  - `validate_output.py` 动态校验 `case_id`、`output_contract` 必填字段、严格有限 JSON（禁止 `NaN`/`Infinity`）、零未替换占位符、零密钥泄露、仅有摘要/元数据时的强制弃权封顶，以及每条 `evidence_quote` 在原文中的逐字/规范化锚定核验。
- **辅助审计渲染（`scripts/render_markdown_report.py`）**
  - 可将 `/app/output/result.json` 渲染为便于第二人逐条复核的 Markdown 评价表 `/app/output/appraisal_report.md`。

**适用条件与边界**：仅基于本地输入语料工作（`live_remote_coverage: false`），不执行联网检索，不宣称全网最新性或未获取全文的引用细节；无可用 PDF 文本层时诚实标记 `ocr_required_or_empty` 并对缺失维度执行 `证据不足` 弃权。

## 好效果

相较基础 Agent 直接输出自由文本摘要，本 Skill 通过“量表驱动检查点 + 原文句/表级定位 + 偏倚四分类 + 缺失证据强制弃权 + 引用图/导入状态边界标注 + 自动化输出校验”的设计，结构化提升了维度覆盖率、可回溯复核性与防幻觉约束。

- **本地可验证测试覆盖**：已编写并运行离线自测套件 `tests/run_self_tests.py`，覆盖全文 PDF/文本评价、仅摘要文献强制弃权封顶、Crossref/EuropePMC 冲突检测与保留引用图/增量导入状态解析、5 类研究设计量表映射、动态 `output_contract` 兼容、畸形/空输入容错、虚假引用片段拦截、Markdown 报告渲染以及提交包合规检查（文件数、体积、扩展名白名单、零缓存/二进制/软链接/密钥）。
- **事实边界声明**：本提交包仅包含离线 Skill 资源与自测脚本，未包含且未运行平台私有正式测试案例，不包含任何伪造或预填的基准测试分数；正式评测对比效果以平台 Harbor 运行实测结果为准。
