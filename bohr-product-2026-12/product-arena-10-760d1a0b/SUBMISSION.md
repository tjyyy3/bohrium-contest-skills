# SUBMISSION — 文献知识图谱构建（`LitKG-Trace`）

## 好任务

科研人员在跨篇精读多篇论文并构建结构化知识图谱时，核心痛点并不是“画出看起来丰富的节点和连线”，而是**结果是否经得起逐条溯源与科学复核**：

1. **来源与元数据污染**：多篇论文混合输入时，基础 Agent 常把主论文的根 DOI/标题/作者误套到第二篇论文上，或把同一篇论文的 JSON 与 Markdown 两种格式误计为“跨篇独立证据”。
2. **定位失真与幻觉补全**：当材料仅提供 JATS 段落编号而无原 PDF 页码时，模型容易伪造“第 1 页”或凭常识编造原文未出现的实体与数值；面对 JSON 中被线性化的化学式/上下标（如 `Cu2O`、`mA cm-2`），若不核对原 XML 容易误读符号和量纲。
3. **证据层级混淆**：将综述转述（“Chen et al. reported…”）、单纯共现或作者推测（“we hypothesize…”）升级为作者直接实验结论，导致图谱可信度失真。
4. **实体对齐“过合并”或“欠合并”**：同义缩写（如 `CO2RR` 与 `carbon dioxide reduction reaction`）易产生重复节点；反过来，同名异物（如两篇论文中缩写均为 `MEC`，但分别指 `Microbial Electrolysis Cell` 与 `Membrane Electrode Cell`）或共享通用术语（如 `OD-Cu`、`DFT`）但物理样品、泛函、电解液与条件完全不同的研究对象，一旦被粗暴合并，会把不同实验条件下的冲突结果混为一谈。
5. **增量更新破坏稳定标识与查询无法回溯**：新论文加入时节点编号重排、冲突被静默覆盖、查询仅给自然语言总结而不返回子图与“无法确定”的边界。

本题要求在一个清晰可复核的闭环内，同时解决**抽得准、连得对、对得齐、查得到/回得去、可增量更新**五个真实科研工程难题，具有很高的复用价值。

---

## 好作品

本项目交付自包含、零外部依赖（纯 Python 3.10+ 标准库）、全 UTF-8 文本化的 Agent Skill —— **`litkg-trace`**（入口为根目录 `SKILL.md`）。

### 核心方法与创新设计

1. **来源隔离与多格式去重摄取（`scripts/ingest_corpus.py`）**：
   - 原生兼容修订后的多篇论文语料结构（`case.json`、`corpus-manifest.json`、`primary-material.json`、`secondary-material.json`、`material.json`、`secondary-publisher.xml` / `.jats.txt`）及通用 JSON/XML/Markdown/TXT/可选 PDF 输入。
   - 严格隔离 `case.json` 根元数据，仅在主论文缺失字段时补齐主论文，绝不污染次论文。
   - 自动识别并合并同篇异格式文件（写入 `deduplicated_alternate_formats`），防止单篇多格式被误判为跨篇证据。
   - 自动区分 `jats_paragraph_id` 与真实 `pdf_page`（无 PDF 时强制 `pdf_page_available=false`），并解析 JATS XML 的 `<sub>`/`<sup>`/公式标记生成 `formula_cross_checks` 供核对。
2. **确定性候选与同名冲突预检（`scripts/extract_candidates.py`）**：
   - 在 Agent 语义抽取前自动挖掘 `全称 (缩写)` 定义、跨篇同名异物告警（`homonym_alerts`）、通用词合并护栏提示（`generic_term_guard_triggered`）、数值与条件线索，以及段落级引文/推测归因信号，减少逐篇手工比对和返工。
3. **双层实体对齐架构与增量图谱构建（`scripts/build_graph.py`）**：
   - **严格原文回查门禁**：每个节点和每条边的 `quote` 必须在 `(source_id, paragraph_id)` 原文中精确匹配；未落地的幻觉引用或非 PDF 来源伪造 `pdf_page` 的条目会被自动拦截隔离至 `rejected_ungrounded_items`。
   - **`canonical_concept` vs `study_instance` 双层解耦**：仅在抽象概念层对齐跨篇共指；物理样品、模型实例、数据集切片和条件绑定结果强制作为 `study_instance` 绑定单一 `study_source_id`，并通过 `instantiates` 边挂接至抽象概念，同时完整记录 `alignment_decisions.merged` 与 `alignment_decisions.not_merged`。
   - **保号增量更新（`--base-graph`）**：新论文合入时 100% 保留既有 `node_id` 不重排，在 `change_records` 中记录新增、合并、阻断与自动检出的极性/优劣冲突（`polarity_contradiction` / `opposite_superiority_claim`），并同步导出 `knowledge_graph.json`、`graph.graphml`、`graph.mmd`（Mermaid）和 `graph_report.md`。
   - **引文降级护栏**：`cited_prior_work` / `background_review` 边若误标 `direct_*` 证据强度，自动降级为 `cited_indirect`。
4. **可回溯子图查询引擎（`scripts/query_graph.py`）**：
   - 内置 6 类可复用查询（`entity_neighborhood`、`path_search`、`cross_paper_comparison`、`evidence_attribution_audit`、`conflict_and_boundary_query`、`condition_filtered_claims`），每次查询均输出子图、逐条原文证据及 `undetermined_or_missing` 边界说明；无证据支撑的路径诚实返回 `status: "undetermined"`。
5. **14 项硬不变量校验与动态契约导出（`scripts/validate_kg.py`、`scripts/export_result.py`）**：
   - 自动读取 `/input/case.json` 中的 `output_contract` 字段并组装 `/app/output/result.json`，最终经 14 项独立校验（原文 100% 匹配、无伪造 PDF 页码、无根元数据泄漏、无同篇格式膨胀、本体合规、`study_instance` 隔离、增量 ID 保留、动态契约齐全、数值有限无占位符等）作为发布闸门。

### 标准调用方式与适用条件

按 `SKILL.md` 中的 6 步 CLI 流程依次运行（均使用 `python -B -X utf8`）：
1. `scripts/ingest_corpus.py --input-dir /input --output-dir /app/work`
2. `scripts/extract_candidates.py --corpus-index /app/work/corpus_index.json --output /app/work/candidates.json`
3. Agent 参照 `references/extraction_protocol.md` 产出逐篇抽取 JSON
4. `scripts/build_graph.py`（先构建主论文底图，再传 `--base-graph` 增量合入次论文）
5. `scripts/query_graph.py`（执行至少 3 个真实查询）
6. `scripts/export_result.py`（导出 `/app/output/result.json` 并运行 14 项校验）

- **适用条件**：科研论文（JSON/JATS XML/Markdown/TXT/可选可提取文本的 PDF）的结构化图谱构建、跨篇对照、冲突审计与证据回溯问答。
- **不适用/边界**：扫描版纯图像 PDF 需先经 OCR；图像像素、缺失附件和底层原始实验表不作推断，均显式记入 `uncertainty`。

---

## 好效果

> **诚实声明**：正式平台的 3 个隐藏科研案例与白板对比由评测平台统一运行生成，本提交不包含任何预制正式答案或臆造的平台跑分。以下仅报告在本提交包内**真实执行的离线自动化测试与合成双论文对照实验**结果。

### 1. 离线全链路自动化测试结果（`python -B -X utf8 tests/run_self_tests.py`）

在内置双论文合成语料（`examples/sample_corpus/`，包含 2 篇独立 CO2RR 论文、同篇 Markdown 副本 `primary-material.md`、含 `<sub>`/`<sup>` 公式的 `secondary-publisher.jats.txt`、同名缩写冲突 `MEC`、同词异样样品 `OD-Cu` / `DFT`、综述转述、推测机制及跨篇极性矛盾）与异常用例（含动态生成的真实 `.xml` 语料）上，全部测试均实测通过（退出码 `0`）：

- **端到端构建与增量更新（`test_1_e2e_incremental`）**：
  - 语料摄取正确识别 `2` 篇独立来源、自动去重 `1` 份同篇 Markdown 副本、提取 `3+` 组 XML 公式核对项、零根 DOI 泄漏、`pdf_page_available=false`。
  - 候选预检自动捕获 `MEC` 同名异物告警。
  - Paper 1 底图 `9` 个节点在 Paper 2 增量合入后 **100% 保留原有 `node_id`**；最终图谱含 `14` 节点（其中 `5` 个跨篇对齐 `canonical_concept`、`4` 个严格隔离的 `study_instance`、`2` 个独立 `MEC` 节点）、`12` 条带条件与归因标签的边、自动检出 `1` 项跨篇 `polarity_contradiction` 冲突；成功导出合法 GraphML、Mermaid 与 Markdown 报告。
  - 执行 `5` 项真实查询：Q1–Q4 返回带原文引用的子图，Q5（无证据支撑的跨节点路径）诚实返回 `status: "undetermined"`。
  - 最终 `/app/output/result.json` 通过 **14/14** 项独立校验（`error_count = 0`）并满足动态 `output_contract`。
- **反幻觉与反伪造页码测试（`test_2_hallucination_and_pdf_rejection`）**：注入 1 条编造引文实体 + 1 条非 PDF 伪造 `pdf_page` 实体，`build_graph.py` 严格拦截 2/2 并隔离至 `rejected_ungrounded_items`。
- **篡改结果独立审计（`test_3_validator_catches_tampered_result`）**：`validate_kg.py` 检出全部 7 类人工植入违规（引用失真、伪造页码、根 DOI 泄漏、`study_instance` 跨篇污染、引文冒充直接证据、查询不足、契约缺字段）。
- **引文降级护栏（`test_4_cited_prior_work_downgrade`）**：误标为 `direct_quantitative` 的 `cited_prior_work` 边被自动修正为 `cited_indirect`。
- **空输入与损坏文件容错（`test_5_empty_and_malformed_inputs`）**：空目录返回 `status: "failed"` 及人工接管建议；次论文 JSON 损坏时保留主论文并返回 `status: "partial"`，无未捕获异常。
- **离线对照消融（`test_6_offline_ablation`）**：在同一合成双论文语料上，将包含典型基线错误模式（同篇格式重计、根 DOI 泄漏、伪造 `page 1`、未验证引文、同名 `MEC` 强行合并、引文冒充直接证据、查询不足）的未护栏基线输出与 `LitKG-Trace` 流程输出提交给同一独立校验器：
  - 未护栏基线输出：仅通过 **8/14** 项校验（触发 **6** 项硬错误）。
  - `LitKG-Trace` 完整流程：通过 **14/14** 项校验（**0** 错误）。
- **提交包合规检查（`test_7_package_hygiene`）**：全部文件为纯 UTF-8 文本、无二进制文件、无 `__pycache__`/`.pyc`、无软链接、无密钥模式，文件数与总字节数远低于平台上限。

### 2. 诚实局限性

1. 实体与关系的深度语义理解仍依赖宿主 Agent 阅读 `corpus_index.json` 后产出抽取 JSON；本 Skill 提供的是候选预检、双层对齐规则、强制原文落地门禁、增量保号机制、图谱查询引擎与 14 项独立审计，而非脱离 LLM 的端到端黑盒神经抽取器。
2. 对纯扫描图像 PDF，若运行环境未提供 OCR 文本层，本 Skill 会如实报告 `pdf_parse_limitation` 与人工接管位置，不凭空猜测内容。
3. 离线对照验证基于本包自带的合成双论文语料，真实竞赛表现以平台在 3 个固定隐藏案例上的运行与人工评审结果为准。
