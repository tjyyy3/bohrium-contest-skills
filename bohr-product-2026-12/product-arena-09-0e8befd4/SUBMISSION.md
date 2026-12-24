# 作品提交说明：科研文献 Nanopublication 证据绑定与质量核验 Skill（`nanopub-evidence-grounder`）

## 好任务

科研阅读与知识抽取的核心痛点，不是“能否总结一段话”，而是能否把论文结论拆解为**可独立判真、可回溯原文、可程序直接解析**的最小知识单元（Nanopublication）。在实际文献问答与知识库构建中，基础 Agent 往往存在四类典型问题：

1. **拆不细**：将整段结论或带多个限定条件的复合句整体塞进单一断言字段，导致无法独立验证真假，也丢失了实验条件与适用边界。
2. **对不上**：引用的证据片段要么经过改写（无法在原文精确检索），要么只取了无关背景句，甚至将文献综述中转述他人工作的句子（`cited_prior_work`）与作者自身实验发现（`direct_finding`）混为一谈。
3. **追不回**：多篇材料或单篇长文中缺少稳定的 `source_id`、页码、段落标识与独立隔离的文献元数据，遇到字段缺失时容易凭先验记忆补全 DOI 或年份。
4. **读不懂与异常静默失败**：输出结构不稳定、缺少受控关系词表映射，且在面对无文字层扫描版 PDF、加密文档、断言与证据极性冲突、跨篇结论矛盾或未报告信息时缺乏显式检测与边界标注。

围绕本题“**拆得细、对得上、追得回、读得懂**”四大目标，构建一个轻量、确定性、且能无缝配合 LLM 语义理解的 Nanopublication Skill 具有明确的科研与工程价值。

## 好作品

本作品（`nanopub-evidence-grounder`）采用“**确定性索引与提示 + 语义拆解 + 严格逐句核验与审计**”的双命令架构，完全基于 Python 3 标准库实现（零外部强制依赖，兼容 `fitz`/`pdftotext`/`pypdf`/`tesseract` 自动探测与纯标准库兜底），通过 Harbor 标准契约路径（`/skills/weekly-skill`、`/input/case.json`、`/app/work`、`/app/output/result.json`）运行：

### 1. 关键流程与脚本组件

1. **`scripts/prepare_case.py`（契约感知、多格式索引与线索挖掘）**
   - 自动解析 `/input/case.json`、`task.md` 及目录内所有 `.pdf`、`.json`、`.md`、`.txt`、`.csv`、`.html` 文件（含内嵌段落/多篇论文列表），动态提取全部 `output_contract` 必需字段。
   - 按文档来源严格隔离元数据（`title`、`authors`、`year`、`doi`、`version`），绝不将主文档元数据交叉复制到其他文献，缺失项统一记为 `"not_reported"`。
   - 为每个文本块、表格、图注分配稳定的 `source_id`、物理页码 `page`、`paragraph_id`/`unit_id` 和 `section`，同时识别加密 PDF（`refused`）、无文本层扫描件（`scanned_no_text_layer`）与 CID 乱码。
   - 自动挖掘复合句拆分提示（`compound_split_recommended`）、定量数值标记、前人引文线索（`citation_attribution_cue`）与推测性措辞（`hedging_speculation_cue`），输出 `/app/work/prepared_case.json` 与带位置锚点的 `/app/work/prepared_text.md`。
2. **Agent 语义拆解（生成 `/app/work/draft_nanopubs.json`）**
   - Agent 对照 `prepared_text.md` 与 `references/relation_vocabulary.json`，将结论拆分为单一原子断言（保留 `conditions`、`scope` 与 `quantitative_value`），逐条抄录原文最小充分片段作为 `evidence_quote`，并区分 `direct_finding`、`cited_prior_work`、`indirect_inference`、`table_or_figure_data` 与 `unreported_or_unverifiable`。
3. **`scripts/build_nanopubs.py` 与 `scripts/validate_output.py`（逐字验证、六维质量审计与契约导出）**
   - **受控词表规范化**：依据 `references/relation_vocabulary.json` 将自然语言关系映射至 23 个受控科学关系谓词，保留 `predicate_raw` 并记录对立关系极性。
   - **逐字证据核验**：在对应 `(source_id, paragraph_id)` 中执行精确及空白/标点规范化子串比对，支持同源段落偏移自动重定位（`anchor_recovered`）；未在原文找到的片段标为 `not_found` 并阻断通过。
   - **确定性质量审计**：检测多句/过长/复合句未拆分警告、证据过宽（`> 650` 字符）或数字缺失警告、**断言与证据极性冲突**（`polarity_conflict_negated_quote_with_positive_assertion`）、**引文误标为直接发现**警告、跨断言对立冲突保留（`conflicts[]`，不强行合并）以及同源重复断言去重。
   - **动态契约导出与终检**：组装 `/app/output/result.json`、`nanopublications.json`、`audit_report.md` 和 `validation_report.json`，并经 `validate_output.py` 验证 `case_id`、`output_contract` 全字段覆盖、数值有限性（禁止 `NaN`/`Infinity`）与禁止占位符。

### 2. 可复用生态资源

- `references/nanopub_schema.json`：完整字段字典与结构规范。
- `references/relation_vocabulary.json`：科学关系受控词表、同义词映射、极性与原子性判定规则。
- `references/benchmark_assertions_sample.json`：20 条覆盖复合句拆分、零关联、引文隔离、推测限定、跨图表、冲突与未报告边界的合成示例模式集（已显式标注 `is_example: true`）。

### 3. 最小调用方式

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B -X utf8 "$SKILL_DIR/scripts/prepare_case.py" --case /input/case.json --task /input/task.md --out-dir /app/work
# Agent 阅读 /app/work/prepared_text.md 并生成 /app/work/draft_nanopubs.json
python3 -B -X utf8 "$SKILL_DIR/scripts/build_nanopubs.py" --case /input/case.json --prepared /app/work/prepared_case.json --draft /app/work/draft_nanopubs.json --out-dir /app/output
```

### 4. 适用条件与边界

- **适用场景**：英文与中文科研论文（PDF、JSON、Markdown、纯文本、CSV、HTML）的原子断言拆解、证据片段绑定、事实核查与结构化知识导出。
- **已知边界**：对于无文字层的纯扫描件 PDF，若运行环境未安装 `tesseract` OCR，系统会明确标记 `scanned_no_text_layer` 并将状态降级为 `partial` 提示人工或视觉接管；对于仅存在于栅格图片内部、未在图注或正文中报告数值的图表数据，不会猜测图像数值。

## 好效果

本提交包**不包含任何官方隐藏测试集或虚构的评测分数**；正式 3 个固定科研案例上基础 Agent 与加载本 Skill 的公平对照结果，由评测平台在 Harbor 环境中统一运行并记录。

为确保工程可靠性与方法可复现性，我们在提交包内提供了完全离线的自测套件 `tests/run_self_tests.py`（所有 PDF、扫描件、加密件与畸形输入均在临时目录动态生成并在测试后清理，提交包内无任何二进制文件）。在当前版本上执行 `python -B -X utf8 tests/run_self_tests.py` 全部通过，覆盖以下核心验证场景：

1. **端到端多格式科研文献拆解与证据绑定**：在合成单篇及多篇 JSON/Markdown/PDF 测试案例上，验证复合句拆分、受控关系映射、逐字引用精确匹配与字符偏移定位、跨源元数据隔离、去重以及 `audit_report.md` / `nanopublications.json` 导出。
2. **质量审计与对抗陷阱拦截**：验证系统能准确捕获并拦截“伪造/不存在的 `evidence_quote`（`evidence_not_found`）”、“证据否定而断言肯定的极性冲突（`polarity_conflict_negated_quote_with_positive_assertion`）”、“将 `et al.` 前人引文误标为直接发现的归因告警”、“过长未拆分复合句告警”以及“跨文献对立结论双边保留（`conflicts[]`）”。
3. **动态 `output_contract` 与异常边界处置**：验证列表型、JSON Schema `properties` 型与自定义字段映射型 `output_contract` 的动态补齐与校验；验证对空文件、畸形 JSON、纯标准库无外部依赖 PDF、无文本层扫描件 PDF（诚实降级 `partial`）与加密 PDF（`refused`）的安全处置，以及验证器对 `NaN` 和 `TODO` 占位符的严格拦截。
4. **提交包合规性检查**：验证全包仅含允许的纯文本扩展名，全部为合法 UTF-8，无 `__pycache__`、无二进制文件、无符号链接、无敏感凭证，且文件数与总大小均严格满足平台约束。
