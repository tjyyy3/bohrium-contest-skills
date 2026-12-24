# 提交说明：深度研究与文献证据综合 Skill（`agent-f8fb8bda`）

## 好任务

科研深度研究不是“把问题改写成几个关键词搜索一遍再拼一段综述”。真实科研场景中，基础通用 Agent 在多步文献调研与综述任务上存在五类高频缺陷：

1. **问题拆解表层化、无依赖规划**：将复杂研究问题简单同义改写，导致多个子问题重复检索同一批文献、遗漏反方/方法学边界视角，或缺乏明确纳排与停止规则。
2. **多步过程不可追溯**：工具调用参数、筛选决定、中间产物与失败记录缺乏结构化留痕，事后无法定位结论产生于哪一步，也无法按记录复跑。
3. **证据表与正文脱节、引文不可核验**：结论句无法回链到具体文献和原文段落定位，甚至在非 PDF 语料上编造页码或改动数值、反转否定词。
4. **冲突结论被强行平均或套话敷衍**：面对条件不同导致的方向相反结论，直接采信一方或用“尚存争议”一带而过，未做实验/人群/方案条件拆解。
5. **事实、推断与研究空白混杂**：把基于检索缺口的“无法确定”包装成确定结论，或用“未来需要更多研究”等空泛套话充当研究空白。

因此，将“问题拆解 DAG 规划 → 多格式语料清点与去重 → 逐条回链的证据矩阵 → 冲突条件分析与真伪核验 → 边界诚实的 MECE 综合输出”固化为可离线核验的 Skill，直接对应真实科研综述与系统筛选的核心痛点。

## 好作品

本作品交付一个**纯 Python 标准库驱动、完全离线可运行、兼容 Harbor 执行契约（`/input/case.json` + `/input/task.md` → `/app/work` → `/app/output/result.json`）**的深度研究 Skill 包。

### 核心架构与关键流程

1. **多格式语料清点与溯源隔离（`scripts/ingest_sources.py`）**
   - `pipeline.py inspect` 自动读取 `/input/case.json`、`task.md` 及语料文件（`.json`、JATS `.xml`、`.md`/`.txt`、`.csv`/`.tsv`、`.pdf` 多级回退提取），保留每条来源的 SHA-256、真实 `locator_type`（`paragraph_id` / `pdf_page` / `row_id`）及 `pdf_page_available` 标记。
   - 自动按 `source_id` / `doi` / 归一化标题对多格式副本去重，避免同一论文的不同文件格式膨胀证据计数；隔离损坏 JSON 与无可选文本层 PDF（标注 `[UNREADABLE_PDF]` 而不编造页码或正文）。
2. **研究问题拆解与检索波次编译器（`scripts/plan_compiler.py`）**
   - `pipeline.py plan` 校验研究简报与每个子问题（研究对象、机制/变量、方法/干预、时间范围、比较维度、证据要求、`depends_on`、视角、检索式、纳排规则与 `stop_rule`）。
   - 基于 Kahn 拓扑排序检测循环依赖与悬空引用，划分可并行的 `Wave 1` 与依赖后置的 `Wave 2+`，检测波次内高重合检索式并审计多视角（主流/反方质疑/方法混杂/应用边界）及 RQ 覆盖度。
3. **证据矩阵编译、逐条回链核验与冲突审计（`scripts/plan_compiler.py` + `scripts/verify_claims.py`）**
   - `pipeline.py verify` 将 `screening_log`、`evidence_records`、`conflicts` 与 `uncertainty_and_gaps` 编译为结构化矩阵，并对每条证据执行确定性核验：来源存在性校验、非 PDF 禁造 `pdf_page` 守卫、精确原文定位与原句匹配、数值/否定极性漂移告警。
   - 自动按 `(sq_id, metric)` 聚合检验方向相反的跨来源结论；若存在未登记冲突或仅用“尚存争议 / mixed results”套话敷衍，立即触发 `CRITICAL` 阻断；对 0 证据覆盖的子问题要求显式登记 `retrieval_gaps` 或 `cannot_determine`。
   - 审计综合正文是否按 MECE 主题组织并包含跨来源句内交叉比较（`>= 2` 独立来源同句对比），并核对每个 RQ 回答的支撑证据及诚实状态降级（`ok` / `partial` / `cannot_determine` / `failed`）。
4. **严格输出契约校验与组装（`scripts/validate_output.py`）**
   - `pipeline.py finalize` 输出 `/app/output/result.json`、`report.md`、`evidence_matrix.csv`、`trace.jsonl` 与 `validation_report.json`，强制执行动态 `output_contract` 字段/文件检查、零 `NaN`/`Inf`、零占位符、CSV 列数一致性与诚实状态守卫。

### 输入输出与适用条件

- **输入**：`/input/case.json`、`/input/task.md` 及语料文件（JSON/XML/MD/TXT/CSV/TSV/PDF）。
- **输出**：`result.json`（含 `case_id`、`status`、`research_brief`、`question_decomposition`、`search_plan`、`screening_log`、`tool_trace`、`sources`、`evidence_matrix`、`conflicts`、`synthesis`、`rq_answers`、`uncertainty_and_gaps`、`verification_summary`、`limitations`、`change_records` 及动态契约字段）、`report.md`、`evidence_matrix.csv`、`trace.jsonl`、`validation_report.json`。
- **适用条件**：核心链路仅依赖 Python 3.10+ 标准库，不依赖外网与外部包；若需解析真实 `.pdf` 文本，自动适配环境中可用的 `PyMuPDF`/`pypdf`/`pdftotext`，缺失或扫描件则诚实降级。
- **包内文件**：`SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`config/output_schema.json`、`references/{research-protocol,contradiction-and-gap-guide}.md`、`scripts/{__init__,common,ingest_sources,plan_compiler,verify_claims,validate_output,pipeline}.py`、`examples/{README.md,sample_case/*,sample_work/*}`（明确标注为合成示意示例，非正式赛题）、`tests/run_self_tests.py`。

## 好效果

说明：以下仅报告在本地离线环境下使用 `python -B -X utf8 tests/run_self_tests.py` 实际运行的 7 组自动化自测结果；本地未运行官方隐藏案例，不宣称官方平台评测分数。

- **端到端标准流程与去重（`test_01_normal_end_to_end`）**：通过 `scripts/pipeline.py run-bundle` 在合成示例 `examples/sample_case/`（并额外注入重复 Markdown 副本 `dup_chen.md`）上完整运行。结果 `status="ok"`、去重后保留 4 条独立来源、`evidence_matrix` 6/6 条全部通过原文回链验证（`citation_trace_rate=1.0`）、子问题覆盖率 `1.0`、跨来源句内对比 `in_sentence_comparisons=2`、`evidence_matrix.csv` 共 7 行且列数一致，`validation_report.json` 通过全部 `output_contract` 校验。
- **冲突检测与反套话校验（`test_02_conflicting_sources`）**：在 `SRC_CHEN2023`（25 MPa，正效应）与 `SRC_KIM2024`（1.5 MPa，无显著增益）存在跨子问题方向冲突时，未登记冲突触发 `CRITICAL` 级 `UNADDRESSED_CONFLICT` 并阻断 `"ok"` 状态；仅填写“尚存争议”触发 `CRITICAL` 级 `BOILERPLATE_CONFLICT_DISMISSAL`；补充完整条件分析与适用边界后，`conflict_resolution_rate=1.0` 且校验通过。
- **覆盖不足与诚实边界（`test_03_insufficient_coverage_and_gaps`）**：新增零证据覆盖的子问题 `SQ4_CALENDAR_AGING` 后，自动生成 `corpus_absence` 检索缺口（`auto_retrieval_gaps=1`，`sq_coverage_rate=0.75`）；若强行将对应 `RQ3` 标为 `answered` 则触发 `OVERCLAIMED_RQ_STATUS` 与 `UNSUPPORTED_RQ_ANSWER`；诚实标注 `cannot_determine` 后输出 `status="partial"` 并通过契约校验。
- **伪造引文、页码与数值漂移拦截（`test_04_ungrounded_claims_and_locator_guards`）**：注入不存在的 `source_id`、非 PDF 来源的 `pdf_page` 定位、篡改原文引句及未在引句中出现的数值后，核验器捕获 `MISSING_SOURCE`、`FABRICATED_PDF_PAGE`、`UNVERIFIED_QUOTE`、`NUMERIC_UNGROUNDED` 等异常，隔离 3 条未通过证据并阻止 `status="ok"`。
- **异常输入隔离（`test_05_malformed_inputs`）**：验证了循环依赖 `depends_on` 阻断（`compile_plan` 报错）、损坏 JSON 与有效 Markdown 并存时的隔离降级（`status="partial"`、`corrupted_files=1`），以及 `validate_output_bundle` 对占位符（`TBD`）与空 `sources` 下虚报 `"ok"` 的拦截（`validator_errors=2`）。
- **空输入诚实失败（`test_06_empty_input`）**：空目录输入下脚本正常退出，输出 `status="failed"`、`sources=[]`、非空 `limitations` 与通过契约检验的 `validation_report.json`。
- **包卫生检查（`test_07_package_hygiene`）**：目录共 24 个纯 UTF-8 文本文件（上限 45），无 `__pycache__`、`.pyc`、符号链接、二进制文件或凭据字符串；`SKILL.md` YAML frontmatter、`SUBMISSION.md` 固定三段标题及 `GITHUB_URL.txt` 均通过校验。

