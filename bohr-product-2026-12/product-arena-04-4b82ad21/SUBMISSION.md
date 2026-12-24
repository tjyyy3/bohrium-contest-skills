# 引言与相关工作写作 Skill 提交说明（`product-arena-04-4b82ad21`）

## 好任务

学术论文的**引言（Introduction）与相关工作（Related Work）**不是简单的背景叙事与文献摘要拼接，而是整篇论文论证合法性的起点。围绕 `task.md` 提出的四个核心问题，通用基础 Agent 在真实科研写作中存在四类高频结构性失效：

1. **立得住不足（空转开篇）**：习惯以“近年来受到广泛关注”“随着……快速发展”等模板句式开篇，缺乏从真实研究脉络、具体科学/工程约束到“为什么现在值得做”的因果链条。
2. **分得清不足（按年罗列而非分组比较）**：将相关工作写成“A (2020) 提出了……，B (2021) 改进了……”式的逐篇摘要流水账，缺少按**问题设定、方法路线、数据与评价方式**组织的横向对照，也常遗漏各工作的适用条件与局限性。
3. **说得实不足（研究空白悬空与断言混杂）**：研究空白直接以“然而鲜有研究关注……”跳出，无法从前文已引文献的共同局限、未覆盖场景或相互冲突结论中逻辑推出，且未区分“文献直接证据”与“作者判断”。
4. **对得上不足（贡献脱节与引用失真）**：贡献条目出现“首次彻底解决”“全面超越”等过度夸大表述，无法与正文实际方法、图表和指标一一对应；同时容易混用引用格式、遗漏关键文献、缺失期刊/年份元数据，甚至生成无法回溯至真实来源的悬空引用。

解决这四类问题，能够把引言与相关工作写作从“主观文本生成”转化为“**证据链驱动、逐条可审计、可直接进入投稿流程**”的结构化科研协作产物。

---

## 好作品

本作品交付一个**纯 Python 3.10+ 标准库驱动、完全离线可验证、兼容 Harbor / DeepSeek Harness 运行时契约**的科研引言与相关工作写作 Skill（`intro-related-work-writer`）。核心设计原则是**“写-证分离（Writer-Verifier Separation）”**：先由脚本完成多源材料摄入与结构化蓝图校验，再基于 `[CITE:...]` 与 `[EVID:...]` 显式锚点成稿，最后通过四维确定性审计与动态契约校验守住事实底线。

### 核心 6 步闭环架构（`scripts/pipeline.py`）

1. **输入契约与真实材料探测（`scripts/inspect_case.py`）**：读取 `/input/case.json` 与 `/input/task.md`，动态解析 `output_contract` 所需字段与文件，识别写作模式（`write_intro_and_related_work` / `write_intro` / `write_related_work` / `revise_draft` / `audit_citations` / `align_contributions`）、语言（`zh` / `en` / `bilingual`）、引用格式（`ieee` / `author_year` / `nature` / `latex` / `gb7714`）及未知格式回退标记，并对全部输入文件计算 SHA-256 与可读性状态（不依赖目录标签臆测内容）。
2. **多源文献与正文事实摄入（`scripts/ingest_literature.py`）**：
   - 支持 `.bib`（BibTeX）、`.ris`（RIS）、`.json`、`.csv`、`.tex`（`\bibitem`）、`.md`/`.txt`、`.docx`（纯标准库 `zipfile` + `xml.etree.ElementTree` 解析）与 `.pdf`（`fitz` → `pypdf` → `pdftotext` 多级降级，不可读扫描件诚实标记 `[UNREADABLE_SOURCE]`）。
   - 对文献去重并检查 `authors`/`year`/`venue`/`title` 元数据完整性（缺失即标 `[MISSING_METADATA]`），从稿件笔记抽取方法模块、图表锚点（`Fig. X` / `Table Y`）与定量指标；文献库为空时诚实标记 `[EMPTY_LITERATURE_BASE]`。
3. **比较矩阵与三维证据蓝图构建（`scripts/scaffold_blueprint.py`）**：
   - 生成人类可审阅的横向比较矩阵 `related_work_matrix.csv`（涵盖 `problem_setting`、`method_route`、`data_and_eval_protocol`、`core_conclusion`、`applicability_conditions`、`limitations`、`source_locator`）与结构化蓝图 `writing_blueprint.json`。
   - 强制建立**研究空白推导链**（`derived_from_ref_ids` + `limitation_type` [`common_limitation` / `uncovered_regime` / `conflicting_conclusions`] + `addressed_by_our_work` + `evidence_status`）及**贡献-证据映射表**（`mapped_method_modules` / `mapped_figures_tables` / `mapped_metrics` + `scope_boundary`）。
4. **锚点驱动多格式渲染（`scripts/draft_renderer.py`）**：
   - 将草稿中的 `[CITE:REF_001]` / `[CITE:cite_key]` 无损渲染为目标格式（`[1]`、`(Author et al., Year)`、`\cite{key}` 等），剥离内部 `[EVID:...]` 标记，同时导出逐句溯源表 `citation_claim_map.json`、可编辑正文 `intro_and_related_work.md`（LaTeX 场景同步导出 `.tex`）及修订记录 `change_records.json`。
5. **四维确定性学术审计（`scripts/audit_writing.py`）**：
   - **立得住（`background_groundedness`）**：拦截中英文空泛开场套话及无引文支撑的背景叙述。
   - **分得清（`related_work_comparability`）**：拦截按年/逐篇流水账模式、检查比较与局限话语线索及方法路线分组数量（`>=3` 篇文献时要求分组比较）。
   - **说得实（`gap_epistemic_validity`）**：核验空白是否由真实目录文献推出（或显式标注 `[AUTHOR_JUDGMENT]` / `[GAP_LACKS_EVIDENCE]`），检查冲突文献是否完成工况/条件调和。
   - **对得上（`contribution_and_citation_integrity`）**：检查 `100%` 引文解析与防越界引用、格式混用检测、元数据缺失告警、未引文献覆检及贡献过度断言/无证据映射拦截；输出 `audit_report.json` 与分级 `review_checklist.md`。
6. **动态契约校验与诚实状态守卫（`scripts/validate_contract.py`）**：
   - 组装 `/app/output/result.json`，动态覆盖 `/input/case.json` 中声明的所有 `output_contract` 必需字段与文件；校验数值有限性（禁止 `NaN`/`Inf`）、禁止残留占位符或未渲染内部锚点，并在存在 `CRITICAL`/`MAJOR` 问题、`[EMPTY_LITERATURE_BASE]` 或 `[UNVERIFIED_CITATION]` 时**严禁虚报 `status="ok"`**。

---

## 好效果

说明：以下仅报告在本地离线环境中**真实执行**的自动化测试与可控对照实验结果（运行命令：`python -B -X utf8 tests/run_self_tests.py`），**未运行**平台隐藏的 3 个正式评测案例，亦不虚构正式测评分数。

### 1. 离线全量自动化测试结果（8/8 PASS）

| 测试用例 | 覆盖场景 | 实测结果 |
|---|---|---|
| `test_01_normal_end_to_end_pipeline` | 端到端 CLI（`inspect` → `ingest` → `blueprint` → `finalize`），覆验 `ieee`、`author_year`、`latex` 三种引用格式 | `PASS`（审计得分 `100.0/100`，引文覆盖率 `100%`，贡献对齐率 `100%`，空白推导率 `100%`，契约校验通过） |
| `test_02_baseline_vs_skill_ablation` | 典型基础 Agent 失效草稿 vs. Skill 闭环成稿可控消融对照 | `PASS`（量化对比见下表） |
| `test_03_conflicting_evidence_and_gap_audit` | 文献结论冲突工况调和与无依据空白拦截 | `PASS`（未调和冲突触发 `UNRECONCILED_CONFLICT`，悬空空白触发 `UNGROUNDED_GAP`；补齐工况条件与推导链后审计通过） |
| `test_04_missing_metadata_and_citation_styles` | `.ris` 缺失期刊字段、混合引用格式、未知目标期刊格式回退 | `PASS`（准确检出 `MISSING_METADATA`、`MIXED_CITATION_STYLE`、`UNKNOWN_CITATION_STYLE`） |
| `test_05_malformed_truncated_and_honesty_guard` | UTF-8 损坏/截断 BibTeX、不可读二进制 PDF、`TODO` 占位符、`NaN` 数值及虚报 `status="ok"` | `PASS`（准确触发 `[SOURCE_TRUNCATED]`、`[UNREADABLE_SOURCE]`、`HONEST_STATUS_VIOLATION` 与 `NaN` 拦截） |
| `test_06_empty_and_missing_inputs` | 空文献库与缺失输入目录 | `PASS`（零编造，诚实输出 `status="cannot_determine"` 且通过契约校验；缺失目录 CLI 返回非零退出码） |
| `test_07_dynamic_output_contract` | 自定义 `case.json` `output_contract` 动态字段与自定义必需文件校验 | `PASS`（缺少 `custom_manuscript.md` 时校验拦截；补齐后校验通过并正确映射自定义字段） |
| `test_08_package_hygiene` | 提交包体积、文件数、纯 UTF-8 文本、无 `__pycache__`/`.pyc`/软链接及元信息规范检查 | `PASS`（见下节交付包实测统计） |

### 2. 可控对照实验实测（`test_02`：同一 `examples/sample_case` 材料下基线失效稿 vs. Skill 引导成稿）

在同一组 4 篇参考文献（`references.bib`）与实验记录（`manuscript_notes.md`）上，对比含典型空转开篇、按年罗列、悬空空白、幻觉引用 `[CITE:ghost2099]`、无图谱映射夸大贡献的基线草稿（Arm A）与经本 Skill 蓝图与审计闭环产出的成稿（Arm B）：

| 评测指标 | 未加载 Skill 典型失效稿（Arm A） | 加载本 Skill 成稿（Arm B） |
|---|---:|---:|
| 审计综合判定（`passed`） | `False` | `True` |
| 四维综合审计分（`overall_audit_score`，满分 100） | `24.0` | `100.0` |
| 立得住分（`background_groundedness`，满分 25） | `13.0` | `25.0` |
| 分得清分（`related_work_comparability`，满分 25） | `7.0` | `25.0` |
| 说得实分（`gap_epistemic_validity`，满分 25） | `4.0` | `25.0` |
| 对得上分（`contribution_and_citation_integrity`，满分 25） | `0.0` | `25.0` |
| `CRITICAL / MAJOR / MINOR` 问题数 | `4 / 8 / 1` | `0 / 0 / 0` |
| 文献目录引用覆盖率（`citation_coverage_rate`） | `0.00%` | `100.00%` |
| 论断-引文可回溯率（`claim_trace_rate`） | `66.67%` | `100.00%` |
| 贡献-证据对齐率（`contribution_alignment_rate`） | `0.00%` | `100.00%` |
| 空白-文献推导率（`gap_grounded_rate`） | `0.00%` | `100.00%` |

### 3. 交付包规范与诚实局限性

- **交付包规格**：共 `29` 个纯 UTF-8 文本文件，总计约 `191.5 KB`（远低于 `<= 45` 文件与 `< 1.8 MB` 限制），零二进制文件、零 `__pycache__`、零 `.pyc` 与软链接。
- **诚实局限性**：
  1. 尚未在平台 Harbor + DeepSeek Harness 上对隐藏的 3 个正式案例运行实测，实际比赛分数以平台官方评测为准。
  2. 空泛开篇、按年罗列与过度断言检测依赖 `config/writing_rules.json` 的规则模式，虽可精准拦截高频套话与幻觉引用，但深层语义转述保真度仍需结合 `review_checklist.md` 与 `related_work_matrix.csv` 由 Agent 或作者复核。
  3. 当输入为纯扫描图像 PDF 且运行环境缺少可用解析/OCR 工具时，本 Skill 坚持标记 `[UNREADABLE_SOURCE]` 并降级状态，绝不猜测或补造原文内容。
