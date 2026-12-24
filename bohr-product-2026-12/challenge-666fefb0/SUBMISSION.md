# 文献与资料自动分类 Skill 提交说明 (`challenge-666fefb0`)

## 好任务

科研人员与课题组的本地资料库通常长期处于“多源混杂、命名失范、版本难辨”的状态：同一个目录里往往同时堆放着期刊正式版 PDF、arXiv/bioRxiv 预印本、审稿修订稿、补充材料（SI）、实验数据表（CSV/JSON）、BibTeX/RIS 题录、课题组版本说明/别名记录，甚至损坏下载页、加密 PDF、无文本层扫描件和编码错乱的中文文本。

现有基础 Agent 或常规资料整理工具在真实场景中普遍存在三类致命缺陷：
1. **停留在聊天建议层面**：只输出口头分类清单或标签列表，没有真正落盘整理目录、规范命名并交付可交接的结构化索引；
2. **仅凭文件名猜类并凭空补全元数据**：遇到下载名失真（如 `download_final_v2.pdf` 或标题与正文不符）时极易误归类，在作者、年份、DOI 缺失时容易“脑补”错误信息，导致标签与原文无法核对；
3. **改名与去重不可逆**：面对同名不同版本、同名不同来源、预印本与正式版（VoR）、正文与补充材料（SI）并存时直接覆盖或误删，事后无法追溯原文件，也无法回滚。

围绕这一真实痛点，构建一个**以原文和物理文件字节为事实依据、全流程可核验、可回滚、幂等可续跑**的科研资料自动分类整理 Skill，能将散乱文献库直接转化为可检索、可交接、可审计的团队知识资产。

---

## 好作品

本作品交付一套完整、零外部强依赖（Python 3.10+ 标准库优先，自动兼容环境预装 `pdftotext`/`pdfinfo`/`pypdf`/`pymupdf`/`tesseract`）的离线可验证 Skill 包（`research-library-classifier`），覆盖题目全部五个核心方向并严格满足六要素（文件类型、元数据字段、目录层级、重复文件、版本差异、权限与来源）的核验要求。

### 关键流程与脚本组件
1. **Step 1 — 物理盘点与出处锚定抽取（`scripts/inventory_extract.py` + `scripts/text_extractors.py`）**：
   - 递归扫描输入目录，计算 `SHA-256`，记录 POSIX 权限/可读性/符号链接/大小/时间戳；
   - 执行魔数检测（`%PDF-`、OpenXML ZIP、HTML 伪装 `.pdf`、零字节、二进制 NUL 等）与多编码回退（UTF-8-SIG/UTF-16/UTF-8/GB18030/GBK/CP1252/Latin-1）+ 中文乱码/mojibake 预警；
   - 支持 PDF（含纯 Python `/Info`、`/Encrypt` 检测、FlateDecode 文本流回退及可选 `--enable-ocr`）、DOCX/XLSX/PPTX（标准库 XML 解析）、BibTeX、RIS、CSV/TSV、JSON、Markdown/YAML frontmatter、LaTeX 与**行政版本说明/别名记录（`admin_directives`）**解析；
   - 每条提取出的元数据均附带 `metadata_provenance`（源文件、方法、行号/字段位置、原文摘录），缺失核心字段如实置 `null` 并写入 `missing_fields`，绝不编造。
2. **Step 2 — 多维分类、受控标签、四级去重与版本谱系（`scripts/classify_organize.py` + `scripts/classifier_engine.py`）**：
   - **防文件名误导的加权分类**：按 `title > keywords > abstract > headings > venue > body >> filename_hint` 加权评分，并强制规则“仅文件名命中不得赢得分类”；支持多标签次级类目、边界模糊预警（`ambiguous_boundary` + 校准置信度降档）及域外文档隔离（`99_Needs_Review/Unclassified`）；
   - **受控词表标签归一**：基于 `config/taxonomy.json` 在六类分面下完成同义词合并、上位词关联与数量封顶，防止标签爆炸；
   - **四级去重与版本谱系**：按 `SHA-256 完全重复 -> DOI / arXiv 基号 -> 规范标题+作者一致性 -> 行政版本说明别名` 构建 `WORK-NNN` 作品组，明确区分：
     - 完全重复副本（`archive_exact_duplicate`，非破坏性归档至 `90_Archive_Duplicates_And_Old_Versions/Exact_Duplicates/`）；
     - 预印本/修订稿与正式版 VoR（按 `published_vor > accepted_manuscript > revised_manuscript > preprint` 保留主版本，旧版本归档至 `Superseded_Versions/`）；
     - 补充材料与数据集（`keep_linked_companion`，关联至同一 `work_group_id`，绝不误判为重复文件）；
     - 跨目录同名无关文件冲突（显式记录 `same_filename_distinct_works` 并生成无冲突目标路径）；
   - **安全命名与降级**：基于 `config/naming_rules.json` 清洗非法字符与 Windows 保留字、支持中英文混合截断与缺字段降级（`UnknownAuthor`/`Undated`/`Untitled`），杜绝静默覆盖；同时支持 `--overrides` 合并人工/版本说明审计确认的元数据修正与 `--case-json` 的 Harbor `output_contract` 字段透传。
3. **Step 3 — 实际落盘、续跑与可验证回滚（`scripts/apply_plan.py` + `scripts/rollback_plan.py`）**：
   - 支持 `dry-run`、`copy`（默认非破坏性落盘）和 `move` 模式及 `--resume` 断点续跑；每次操作前后校验 `SHA-256`，拒绝覆盖已有文件，输出 `operation_log.jsonl`、`rollback_manifest.json` 和 `before_after_diff.json`；
   - `rollback_plan.py` 可对 `copy` 或 `move` 执行一键回滚并逐文件复验 `SHA-256`。
4. **Step 4 — 索引检索与独立契约校验（`scripts/query_index.py` + `scripts/validate_output.py`）**：
   - 提供按类目、受控标签、版本阶段、重复状态、作品组、缺失字段、不确定性和全文关键词的出处检索；
   - `validate_output.py` 独立核查 100% 输入文件守恒、六要素完整性、反幻觉出处门控、目标路径零冲突、落盘文件 `SHA-256` 一致性、重复运行幂等性以及 `NaN`/占位符零容忍。

### 适用条件与局限
- **适用条件**：本地或容器内具备 Python 3.10+ 即可离线运行；若容器预装 `pdftotext`/`pdfinfo`/`pypdf`/`pymupdf` 及 `pdftoppm`/`tesseract`，可自动增强复杂排版 PDF 与扫描件 OCR 文本提取能力。
- **已知边界**：
  1. 离线纯 Python PDF 回退解析器主要覆盖标准未加密文本流（含 FlateDecode），对复杂字体 ToUnicode CMap 或纯图像扫描件依赖外部 `pdftotext`/`pymupdf` 或 `--enable-ocr`；无法提取时诚实隔离至 `Quarantine_OCR_Needed` 而不猜测内容；
  2. 默认主题词表覆盖 8 大主流科研学科，对高度细分或自定义课题目录，建议配合 `--taxonomy` 或 `--overrides` 使用；
  3. 本 Skill 不执行外部网络查重或在线 CrossRef/arXiv API 补全，以保证离线可复现与零幻觉边界。

---

## 好效果

本提交严格区分**本地离线自测验证结果**与**平台正式隐藏案例评测结果**：正式 3 案例与基础 Agent 对照分由平台 Harbor 评测环境统一运行生成，本说明不编造任何官方榜单或隐藏案例分数。

在提交前，我们使用 `python -B -X utf8 tests/run_self_tests.py` 对本 Skill 完成了完整离线自测验证（涵盖 5 个测试套件、含 23 文件多形态压力库及 6 文件最小示例库）：
1. **端到端分类、标签与防误导验证**：在包含 Markdown、合成 PDF（FlateDecode 文本流）、合成 DOCX、BibTeX、RIS、CSV、JSON、GBK 中文文献的 23 文件测试库中，全部 23 个输入文件实现 100% 守恒覆盖；跨学科文献准确打出主类目与次级多标签；刻意构造的“文件名写 `quantum_physics_2025.txt` 但正文为 2022 气候碳排放”对抗样本被准确归入地球与环境科学并触发 `filename_content_conflict` 警告；边界模糊文档准确触发 `ambiguous_boundary` 与置信度降档；域外日常清单准确进入 `Unclassified` 隔离区。
2. **去重、版本谱系与同名冲突验证**：同一论文的正式版 VoR、完全重复副本、arXiv 预印本、补充材料 CSV 以及经行政版本说明关联的别名草稿被归入同一 `WORK-NNN` 作品组，准确保留 VoR 为主版本、归档重复副本与旧预印本、并将补充材料标记为 `keep_linked_companion`；两个不同目录下同名为 `notes.md` 的无关领域笔记被识别为 `same_filename_distinct_works` 并分配互不冲突的目标路径。
3. **异常与极端边界鲁棒性验证**：空输入目录、零字节 `.pdf`、截断损坏 `.pdf`、HTML 伪装 `.pdf`、`/Encrypt` 加密 `.pdf`、无文本层纯图像扫描 `.pdf`、损坏 `.json`、GBK 中文编码与 mojibake 样本均被准确识别、隔离并记录在 `failures_and_recovery` 与 `uncertainty`，全程零崩溃、零编造元数据。
4. **可逆执行、断点续跑、幂等性与契约防线验证**：`apply_plan.py`（`dry-run` / `copy` / `--resume` / `move`）与 `rollback_plan.py` 全流程通过，`move` 回滚后 23 个源文件的路径与 `SHA-256` 逐字节完全复原；两次独立运行通过 `validate_output.py --compare-result` 严格幂等校验；反向负例测试确认 `validate_output.py` 会直接拦截缺少出处证明的“编造元数据”与 `TBD` 占位符。
5. **发布包卫生校验通过**：全包均为合法 UTF-8 文本文件，无二进制文件、无符号链接、无 `__pycache__`/`.pyc`、无凭据泄露，文件数与总大小均远低于平台限制。
