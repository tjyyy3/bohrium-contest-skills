# 提交说明：深度研究与文献证据综合 Skill（`agent-f8fb8bda`）

## 好任务

科研深度研究不是“把问题改写成几个关键词搜索一遍再拼一段综述”。真实科研场景中，基础通用 Agent 在多步文献调研与综述任务上存在五类高频缺陷：

1. **问题拆解表层化、无依赖规划**：将复杂研究问题简单同义改写，导致多个子问题重复检索同一批文献、遗漏反方/方法学混杂视角，或缺乏明确纳排与停止规则。
2. **多步过程不可追溯、缺少覆盖度与重规划闭环**：工具调用参数、筛选决定、子问题覆盖矩阵及缺口驱动的迭代重规划缺乏留痕，事后无法定位结论产生于哪一步，也无法按记录复跑。
3. **证据表与正文脱节、引文不可核验**：结论句无法回链到具体文献和原文段落定位，甚至引用已被排除的文献、在非 PDF 语料上编造页码，或篡改数值、反转否定极性。
4. **冲突结论与方法学分歧被强行平均或套话敷衍**：面对条件不同或方法学混杂导致的相反结论，直接采信一方或用“尚存争议 / mixed results”一带而过，甚至在真正未解冲突上仍宣称问题已完全回答。
5. **事实、推断与研究空白混杂，输出契约漂移**：把基于检索缺口的“无法确定”包装成确定结论，用“未来需要更多研究”等套话充当研究空白，或遗漏 `case.json` 中动态要求的嵌套字段与类型约束。

因此，将“多格式语料清点去重 → 子问题 DAG 拆解与覆盖矩阵 → 缺口驱动迭代重规划 → 逐条原文回链与冲突条件分析 → 动态输出契约与诚实状态校验”固化为精简、高可靠的离线 Skill，直接击中科研深度研究的核心痛点。

## 好作品

本作品交付一个**纯 Python 标准库驱动、15 个纯 UTF-8 文本文件、零外部依赖、强制两步命令闭环、完全兼容 Harbor 执行契约（`/skills/weekly-skill` + `/input/` → `/app/work` → `/app/output/result.json`）**的深度研究 Skill 包。

### 强制两步命令流程（CWD 无关，默认 `python3 -B -X utf8`）

1. **命令 1：输入契约解析与多格式语料清点（`pipeline.py inspect`）**
   - 自动读取 `/input/case.json`、`task.md`（支持从 `task.md` 回退提取 `RQ`）及多格式语料（`.json`、`.jsonl`/`.ndjson`、JATS `.xml`、`.html`/`.htm`、`.md`/`.txt`、`.csv`/`.tsv`、`.pdf` 四级回退提取），保留每条来源的 SHA-256、真实 `locator_type` 及 `pdf_page_available` 标记。
   - 子目录同名文件自动采用相对路径消歧，防止误合并不同研究；同一论文的多格式副本按 `source_id`/`doi`/显式标题去重，不膨胀证据计数；损坏 JSON/JSONL 行与无文本层 PDF（标注 `[UNREADABLE_PDF]`）独立隔离；自动生成 `/app/work/research_workspace.template.json`。
   - 完整解析动态 `output_contract`（支持 `result_json_fields`、`required_fields`、标准 JSON Schema `required`/`properties`、嵌套点路径及预期类型、必需文件列表）。
2. **撰写统一工作区（`/app/work/research_workspace.json`）**
   - 按 `references/research-protocol.md` 编写研究简报与 16 字段子问题 DAG（含 `depends_on` 与反方/方法学视角）、缺口/冲突触发的 `replanning_log`、全量 `screening_log`、原文逐字回链的 `evidence_records`、冲突条件分析 `conflicts`、三层认知边界 `uncertainty_and_gaps`、MECE 综合 `synthesis_draft` 及动态契约 `extra_fields`。
3. **命令 2：一键编译、确定性审计与契约校验组装（`pipeline.py finalize`）**
   - **DAG 与覆盖矩阵编译（`scripts/plan_compiler.py`）**：Kahn 拓扑排序划分并行/依赖波次，拦截循环依赖、悬空依赖、未映射 RQ 与高重合检索式，构建逐子问题 `coverage_matrix` 与统一列宽 CSV。
   - **确定性核验门禁（`scripts/verify_claims.py`）**：执行来源存在性、禁引已排除文献（`EXCLUDED_SOURCE_CITED`）、非 PDF 禁造页码、精确原文定位与逐字引文匹配、化学式免疫的独立数值核对（支持 `1.8 == 1.80`）与否定极性防反转校验；跨标点/空格归一化指标名自动检测方向冲突，拦截套话敷衍、冲突伪造引用，强制 `unresolved_genuine_conflict` 同步登记至 `cannot_determine` 并降级父 RQ；支持中英文无缝句内跨源对比计数与反套话研究空白校验。
   - **动态契约校验与诚实状态守卫（`scripts/pipeline.py`）**：输出 `/app/output/result.json`、`report.md`、`evidence_matrix.csv`、`trace.jsonl` 与 `validation_report.json`，强制 `allow_nan=False`、零占位符、动态 JSON Schema 字段/嵌套路径/类型校验（不伪造未知必填字段）与诚实 `status`（`ok` / `partial` / `cannot_determine` / `failed`）守卫；即使空语料或直接 `inspect -> finalize` 也能无报错输出诚实 `failed` 结果。

### 适用条件与包内结构（共 15 个 UTF-8 文件）

- **运行环境**：Python 3.10+ 标准库即可完整离线运行；所有 `.py` 文件顶部声明 `sys.dont_write_bytecode = True`，杜绝 `__pycache__`。
- **包内文件**：`SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`config/output_schema.json`、`references/research-protocol.md`、`scripts/{common,ingest_sources,plan_compiler,verify_claims,pipeline}.py`、`examples/{README.md,sample_case/{case.json,sources.json},sample_work/research_workspace.json}`（明确标注为合成示意示例，非正式赛题）、`tests/run_self_tests.py`。

## 好效果

说明：以下仅报告在本地离线环境下通过 `python -B -X utf8 tests/run_self_tests.py` 实际运行的 8 组自动化与对抗自测结果；本地未运行官方隐藏案例，不宣称官方平台评测分数。

- **两步命令端到端标准流与去重（`test_01_normal_two_command_end_to_end`）**：在无关 CWD 下执行 `inspect` → `finalize --strict-verify`，并在合成语料中注入重复 Markdown 副本 `dup_chen.md`。结果 `status="ok"`、去重保留 4 条独立来源、`coverage_matrix` 3 行、`replanning_log` 1 轮、`evidence_matrix` 6/6 全通过原文回链（`citation_trace_rate=1.0`、`sq_coverage_rate=1.0`、`conflict_resolution_rate=1.0`）、句内跨源对比 `in_sentence_cmp=2`，CSV 7 行列宽一致，`validation_report.json` 全部通过。
- **跨指标格式冲突检测、反套话与未解冲突诚实降级（`test_02_conflicts_metric_norm_and_unresolved_honesty`）**：将同指标改写为 `"Critical Current Density"` 仍准确触发 `UNADDRESSED_CONFLICT`；嵌入式套话（`"Studies show mixed results and further study is needed."`）触发 `BOILERPLATE_CONFLICT_DISMISSAL`；冲突内伪造引用触发 `CONFLICT_UNVERIFIED_REF`；`unresolved_genuine_conflict` 未同步登记 `cannot_determine` 或父 RQ 仍标 `"answered"` 时分别触发 `UNLOGGED_UNRESOLVED_CONFLICT` 与 `OVERCLAIMED_UNRESOLVED_CONFLICT` 并阻断 `"ok"`；完善条件分析后 `conflict_resolution_rate=1.0`。
- **覆盖缺口、反套话研究空白与诚实弃权（`test_03_coverage_gaps_boilerplate_and_honest_abstention`）**：空泛空白描述（`"More research is needed."`）触发 `BOILERPLATE_GAP`；零证据覆盖子问题 `SQ4_CALENDAR_AGING` 自动登记 `corpus_absence` 缺口并在 `coverage_matrix` 标为 `gap_documented`（`sq_coverage_rate=0.75`）；强标 `RQ3="answered"` 被阻断，诚实标为 `cannot_determine` 后输出 `status="partial"` 并通过契约校验。
- **伪造/已排除来源、数值漂移与否定反转拦截（`test_04_ungrounded_claims_excluded_sources_and_numeric_fidelity`）**：准确捕获 `MISSING_SOURCE`、`EXCLUDED_SOURCE_CITED`、`FABRICATED_PDF_PAGE`、`UNVERIFIED_QUOTE`、`UNKNOWN_SQ_ID`、`NUMERIC_UNGROUNDED`（含仅出现在 `claim_text` 的漂移值 `9.99`）与 `NEGATION_POLARITY_ALERT`；同时确认 `1.8 == 1.80` 及化学式 `Li6PS5Cl` 零误报（`formula_fp=0`），隔离 4 条不合格证据。
- **动态 JSON Schema `output_contract` 与嵌套路径校验（`test_05_dynamic_json_schema_output_contract`）**：在 `case.json` 中声明 JSON Schema `required`/`properties`、嵌套必填对象 `custom_metrics.{screened_count,protocol_tag}` 及类型约束后，缺失必填字段与类型错配（字符串冒充整数）均被拦截而非静默伪造；经 `extra_fields` 点路径补全后通过校验。
- **多格式语料、子目录同名隔离与中文句内跨源对比（`test_06_multiformat_corpus_cjk_comparison_and_collision_safety`）**：验证 `.jsonl`（隔离 1 行损坏记录并保留有效记录）、`.html`、`task.md` 回退提取 `RQ1`、以及 `study_a/notes.md` 与 `study_b/notes.md` 同名不误合并（共保留 5 条独立来源）；验证无空格中文句（`与SRC_A相比，SRC_B...`）正确识别 `cjk_in_sent_cmp=1`。
- **循环依赖、空输入直通 `finalize` 与异常守卫（`test_07_malformed_cyclic_and_direct_finalize_on_failed`）**：循环依赖 `depends_on` 被阻断；空目录直接执行 `inspect` → `finalize` 无报错退出并输出诚实 `status="failed"` 与有效 `validation_report.json`；`validate_output_bundle` 准确拦截 `NaN`、`TBD` 占位符及空 `evidence_matrix`/未完成 RQ 下虚报 `"ok"`（4 项错误全捕获）。
- **包卫生与设计-行为一致性审计（`test_08_package_hygiene_and_design_alignment`）**：整包共 15 个纯 UTF-8 白名单扩展名文本文件（上限 16），所有 `.py` 文件均内置 `sys.dont_write_bytecode = True`，零 `__pycache__`、零 `.pyc`、零符号链接、零二进制与凭据；`SKILL.md` 行数、YAML frontmatter、`/skills/weekly-skill/` 绝对路径、`python3 -B -X utf8`、`SUBMISSION.md` 固定三段标题及 `GITHUB_URL.txt` 全部校验通过。
