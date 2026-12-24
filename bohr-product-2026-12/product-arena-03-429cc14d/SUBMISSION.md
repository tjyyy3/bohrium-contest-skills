## 好任务

学术写作中的参考文献与引用管理是一类高频、强约束、极易出错的真实科研痛点。基础 Agent 或通用对话工具直接修改稿件与文献表时，常同时暴露四个典型失败模式：

1. **挂得不对**：把引用笼统堆在段落末尾或无关图表注附近，未落到需要证据支撑的具体论断句，难以稳定处理一句多引、多句一引及不同引文体制（顺序编码制、著者—出版年制、脚注）。
2. **编得不顺**：稿件增删引用或调整章节顺序后，正文编号出现跳号、乱序、与文末列表脱节，或遗漏图注、表注与附录中的交叉引用。
3. **收得不净**：多库导出（BibTeX、RIS、EndNote、CNKI 等）中同一篇文献以中英文题名、预印本与正式期刊版、会议版与期刊版重复出现；简单规则要么漏合并，要么把同名作者的不同论文误合并。
4. **对得不上**：存在正文引用落空（幽灵引用）、文末条目未被引用（孤立条目）、元数据冲突或缺失被“脑补”填平，以及正文论断与所引文献摘要/原文主题或方向不一致却未被检出。

围绕这一明确、可核验的任务，本 Skill 聚焦“真实稿件 + 真实文献库（及可选本地 PDF/原文）”输入，以最小且完整的确定性离线流水线输出可继续编辑的成品、同步文献表与逐条回溯的审计记录。

## 好作品

本作品打包为轻量、纯 Python 3 标准库优先的离线 Skill（零外部必填依赖，兼顾 Harbor 容器中可选的 `pdftotext`、`python-docx`、`soffice`/`pdftoppm` 能力），核心结构如下：

- **声明式规则与标准库配置**：
  - `references/citation_styles.json`：定义 `GB/T 7714-2015`、`APA 7`、`IEEE`、`Nature`、`Vancouver`、`Chicago` 的正文引用样式、上标/范围压缩、文末文献类型标识（`[J]`/`[C]`/`[M]`/`[D]`/`[EB/OL]`）、中英文作者截断（`等` / `et al.`）与必填字段检查规则。
  - `references/dedup_and_audit_rules.json`：定义多级去重判据、正式版优先于预印本的版本优先级、防误合并守卫（Anti-False-Merge Guard）及标准化问题编码体系。
- **确定性核心引擎（`scripts/lib/`）**：
  - `parsers.py`：自动发现并解析 `case.json`、`task.md`、动态 `output_contract`，支持 `BibTeX`、`.ris`、EndNote `.enw`、CNKI/RefWorks 导出、`CSV/TSV`、`JSON/JSONL` 及纯文本编号文献表，以及 `.md`/`.txt`/`.tex`/`.docx`（纯标准库 XML 解析含表格与脚注）与 `.pdf` 文本提取，并在文件损坏、编码回退或格式不支持时优雅降级。
  - `dedup_and_verify.py`：执行四级可解释去重（精确 DOI/arXiv/PMID → 预印本与正式版归并 → 双语题名关联 → 标题+作者+年份匹配），保留字段级来源映射（`field_sources`）；显式拦截“不同正式 DOI”或“同作者不同题名”误合并并记录 `anti_false_merge_preserved`；执行 DOI 语法与占位符检查、必填字段缺失标注及本地附带原文交叉核验，绝不编造缺失字段。
  - `manuscript_engine.py`：按正文、图注/表注、附录分区解析稿件，执行论断级引用匹配与定位（避免向图注盲插）、顺序编码连锁重排与范围压缩（如 `[1-3]`）、著者—出版年同作者同年消歧（`2023a`/`2023b`）、脚注同步、幽灵/孤立引用检出，以及逐句论断—来源一致性审计与统一 diff 生成。
  - `formatter.py`：输出目标规范文献表及无损元数据转换结果（`references_canonical.bib`、`references_canonical.ris`）。
- **两步强制 CLI 工作流与语义协同机制**：
  - 命令 1（`scripts/run_citation_pipeline.py`）：保存不可变原始文献快照 `/app/work/input_snapshot.json`，产出全套可编辑成品、审计报告、差异文件、动态契约 `result.json` 与待复核队列 `/app/work/review_queue.json`。Agent 可针对模糊条目或复杂语义判断写入 `/app/work/overrides.json` 后重跑命令 1，由确定性引擎原子级重算编号、交叉引用与 diff，杜绝手工改号失同步。
  - 命令 2（`scripts/validate_output.py`）：强制校验有限 JSON、动态 `output_contract` 覆盖、交付文件完整性、连续编号、无重复规范键以及诚实状态/不确定性披露。

## 好效果

本 Skill 的效果验证严格区分“离线自测已验证能力”与“平台固定案例评测范围”，不虚构任何正式评测分数或白板对照数值：

- **离线自动化自测验证（`tests/run_self_tests.py`）**：
  - 覆盖 7 组端到端与边界场景，全部通过：
    1. 六类动作全链路（GB/T 7714-2015 顺序编码、中英文双语文献、预印本与正式版去重、图注/附录连锁重排、占位符/高置信论断补引、幽灵引用与孤立条目检出、论断极性冲突告警、本地来源交叉核验）。
    2. 多格式库导入（BibTeX + RIS + EndNote + CNKI）与 `APA 7` 著者—出版年转换及同作者同年消歧（`2023a`/`2023b`）。
    3. 防误合并守卫测试：确认同作者不同论文保持分离并写入 `anti_false_merge_preserved`，同时边界相似度对进入 `AMBIGUOUS_DEDUP` 待复核队列。
    4. 动态 `output_contract` 兼容测试：覆盖列表型、JSON Schema 属性型与自定义字段型契约，并通过 `validate_output.py` 强制校验。
    5. LaTeX（`\cite{}`/`\bibitem`）、纯标准库生成的 `.docx`、损坏 `.bib`、占位 DOI 与空输入目录的异常处理与诚实降级（`partial` / `blocked`）。
    6. `overrides.json` 语义复核后原子级重同步与 diff 更新测试。
    7. 包体合规自检：校验文件数、总大小、扩展名白名单、UTF-8 编码、无 `__pycache__`、无符号链接、YAML frontmatter 与三段式 `SUBMISSION.md` 结构。
- **平台测评边界**：正式 3 个固定科研案例的实际得分及与基础 Agent 的前后对照增益由赛事平台统一在 Harbor 环境中执行并生成，本提交不包含预制答案或非真实跑分。
