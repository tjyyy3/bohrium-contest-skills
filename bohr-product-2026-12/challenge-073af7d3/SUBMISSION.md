# 研究前沿与趋势分析 Skill 提交说明（`challenge-073af7d3`）

## 好任务

在真实科研选题与文献综述中，研究人员判断一个方向“现在做到哪、往哪走、哪里还空着”，往往不是靠单次关键词检索，而是需要跨年份、跨子领域综合检验：产出在哪些年份抬升或回落、增长是否受发表口径（`published_year` / `online_year` / `preprint_year`）影响、主题何时出现/合并/分裂/衰退、术语更换是否掩盖了同一问题、各阶段有哪些代表性工作（避免仅按总被引排序遗漏近期突破和长尾方法首创）、以及哪些研究空白有正证据支撑而非检索遗漏。

基础通用 Agent 在此类任务中常出现五类失真：把检索前几条当成“前沿”、把关键词绝对频次当成“趋势”、把术语漂移当成“新主题”、把高总被引当成“代表作”、把“未检索到”当成“研究空白”，且缺少可复算的统计口径与源码级证据回链。本课题围绕时间趋势、主题演化、代表性工作选取、研究空白识别与结论边界五项核心要求，构建可离线复跑、可独立核验、可对接任意 `output_contract` 的科研趋势分析 Skill，具有明确的真实科研价值与可度量检验标准。

## 好作品

本作品交付一套仅依赖 Python 3.12+ 标准库的纯文本 Skill 包（UTF-8，零二进制文件、零第三方强依赖），目录结构如下：

- `SKILL.md`：包含规范 YAML frontmatter（`name` / `description`）与完整执行协议，覆盖 Harbor 运行约定（`/input/case.json`、`/app/work`、`/app/output/result.json`）、时间口径归一、主题演化分析、代表作多维筛选、正证据空白判定、异常兜底与适用边界。
- `scripts/common.py`：通用 UTF-8 I/O、有限浮点校验（禁止 `NaN`/`Inf`）、DOI/标题去重规范化、多口径年份解析（`published_year` / `online_year` / `preprint_year` / `metadata_year` / `inferred_from_text` / `missing` 并记录口径冲突）及可选 PDF 文本抽取接口（优先 `pdftotext` 或可选 Python 库，无工具或扫描件则诚实标记 `pdf_empty_or_scanned_needs_ocr`）。
- `scripts/ingest_corpus.py`：多格式文献摄取与规范化脚本，支持 `case.json`、JSON/JSONL/NDJSON、CSV/TSV、BibTeX（`.bib`）、RIS（`.ris`）、Markdown/TXT 与 PDF 引用文件；保留纳排状态（`included` / `excluded`）、精确来源定位（`source_file` + `locator`）、去重合并日志与畸形行诊断。
- `scripts/analyze_trends.py`：
  1. **时间趋势与拐点**：生成连续年份序列（含零产出中间年份）、语料占比、同比增速（未定义基线显式标为 `undefined_*` 而非 `null`）、爆发 z-score（`burst_z_score`）、拐点识别（`takeoff_inflection` / `local_peak_turn`）、末年截断预警（`partial_final_year_warning`）及单年/稀疏语料保护（`single_year` / `sparse` 时抑制虚假多年度增速与爆发指标）。
  2. **主题演化与术语漂移**：自动划分时间阶段（`Early`/`Expansion`/`Frontier`），基于规则词表与跨期上下文 Jaccard 相似度识别别名合并与未标注术语漂移（`terminology_drift`），对语境割裂的高频词输出同形异义告警（`homonym_warnings`），并检测阶段间的主题合并（`topic_convergence_or_merge`）、分裂（`topic_branching_or_split`）与方法范式迁移（`method_evolution`）。
  3. **多准则代表作选取**：结合 `foundational_pioneer`、`topic_originator`（保护长尾首创工作）、`high_velocity_impact`（按发表年龄归一化的年均引文速度，缓解新论文引文滞后偏倚）与 `cross_topic_bridge`，避免单一总被引排序偏倚。
  4. **冲突与正证据空白识别**：识别同一主题内的正反立场冲突、子语料库趋势背离与文本矛盾标记；从重复未解局限（`recurring_unsolved_problem`）、特定尺度/边界失效（`documented_method_or_regime_limitation`）、未决经验冲突（`unresolved_empirical_conflict`）及受声明检索范围约束的未覆盖单元（`bounded_matrix_unexplored_cell`）构建研究空白，严禁把“0 命中”直接等价为全局空白。
  5. **三元结论边界**：显式拆分 `observed_facts`、`bounded_inferences`、`indeterminate_and_uncertain` 与 `forecasting_boundaries`。
- `scripts/validate_contract.py`：严格契约与溯源校验器，兼容 JSON Schema、嵌套模板字典、字段列表及默认 Harbor 契约，强制检查 `case_id` 一致性、零 `NaN`/`Inf`/`null`、引用 `record_id` 全部落盘在 `sources`/`evidence_matrix` 中，以及空白主张必须附带 `search_scope_checked` 与证据引用。
- `scripts/run_pipeline.py`：一键编排端到端流程，输出 `result.json`、`normalized_corpus.json`、`analysis.json`、`evidence_matrix.json`、`trend_report.md` 与 `validation_report.json`。
- `references/`：`methodology-and-metrics.md`、`harbor-execution-guide.md`、`default-taxonomy-aliases.json`。
- `examples/`：`sample_case.json`、`sample_output_result.json` 与 `README.md`（明确标注为合成示意示例，不冒充正式案例）。
- `tests/run_self_tests.py`：离线自测套件。

### 一键运行与校验方式

```bash
python -B -X utf8 scripts/run_pipeline.py --case examples/sample_case.json --out-dir /tmp/trend_out
python -B -X utf8 scripts/validate_contract.py --result /tmp/trend_out/result.json --case examples/sample_case.json --corpus /tmp/trend_out/normalized_corpus.json
python -B -X utf8 tests/run_self_tests.py
```

适用条件：适用于有明确检索范围与本地文献集合（结构化元数据或全文文本）的研究前沿/趋势/综述/空白审计；不适用于无本地材料支撑的全局新颖性声明，亦不替代缺少原始数值表时的定量效应量 Meta 分析。

## 好效果

由于官方平台三个固定案例及基础 Agent / 加载 Skill Agent 的线上盲测对照由评测环境执行，当前本地环境未运行正式线上案例，亦不虚构任何平台对比分数。已完成的可核验离线实测与自检证据如下：

1. **离线全套自动化自测（`python -B -X utf8 tests/run_self_tests.py`）**：
   - 7 项单元测试全部通过（`Ran 7 tests ... OK`，无跳过或放宽断言）：
     - `test_01_normal_multiformat_and_sample_case`：验证 JSON + CSV + BibTeX + RIS + Markdown 多格式联合摄取、DOI 去重合并、`mpnn/gcn/gnn -> graph neural network` 术语归一、多角色代表作选取及 `examples/sample_case.json`（12 条合成记录，含 1 条缺年、1 条被排除记录、2025 末年截断、预印本/见刊双口径与正反结论冲突）全流程通过契约校验。
     - `test_02_sparse_and_single_year_honesty`：验证单年份语料自动标记 `status="partial_with_warnings"` 与 `temporal_adequacy="single_year"`，抑制年度爆发与 CAGR 伪造。
     - `test_03_conflicting_trends_and_opposing_evidence`：验证同时保留主题内正反立场冲突、子语料库趋势背离与文本矛盾线索，并上升为 `unresolved_empirical_conflict` 研究空白。
     - `test_04_malformed_inputs_graceful_handling`：验证损坏 JSONL 行、异常列数 CSV 行与非法年份字符串均能降级跳过或标记警告而不中断流水线。
     - `test_05_empty_input_honest_insufficient`：验证 0 条输入诚实输出 `status="insufficient_data"` 与空趋势/空空白列表。
     - `test_06_arbitrary_output_contract_validator`：验证校验器对 JSON Schema、模板字典、字段列表三种契约形式的兼容性，并能拦截 `NaN`、`null` 与孤立未溯源 `record_id`。
     - `test_07_cli_entrypoint_and_package_hygiene`：验证 CLI 端到端命令退出码为 0，且全包满足 UTF-8 纯文本、无 `__pycache__`/`.pyc`、无密钥泄漏、文件数与体积上限要求。
2. **与基础 Agent 原始做法的机制差异**：相比直接依赖模型自由总结，本 Skill 将时间口径检查、连续年份/占比计算、术语漂移归一、年龄归一化代表作选择、冲突保留与空白边界校验固化为可复算脚本与校验门禁，确保输出在结构化核验阶段即可拦截无来源引用与越界推断。
