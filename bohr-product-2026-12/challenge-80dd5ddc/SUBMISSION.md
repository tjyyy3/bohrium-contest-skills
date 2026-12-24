# SUBMISSION — 科研知识库问答（`SciKB-Trace`）

## 好任务

科研团队在长期项目推进中会积累大量跨目录、跨格式（Markdown、JSON、XML、CSV、TXT、PDF 等）的实验记录、SOP 规范、指标表与历史归档。直接让通用 Agent 在其中做“科研知识库问答”时，常见四类真实痛点：

1. **版本错位与副本重计**：同一份 SOP 存在 `v1_deprecated`、`v2_active` 及同名副本，基础模型容易把已淘汰旧版当成现行规范，或把完全相同的镜像副本误当成多条独立证据。
2. **引用漂移与定位不可核对**：回答看似通顺，却缺少精确到文件、版本与段落/行号/XPath/JSONPath 的逐句回链，甚至在无 PDF 时编造页码，他人无法按记录回到原文复核。
3. **跨文档冲突被静默抹平**：不同实验组或不同设备对同一样品给出矛盾数据时，通用问答倾向于只采信其一或含糊平均，掩盖关键科学分歧。
4. **缺证、受限或不可读材料仍强行作答**：当知识库确实未覆盖所问参数、目标文档权限受限、文件损坏或为无文本层扫描件时，模型容易靠参数记忆“脑补”，而未如实拒答并说明缺口与恢复路径。

本题要求把**资料盘点（文件类型、元数据、目录层级、重复文件、版本关系、权限来源六维）**、**多文件检索与多跳回链问答**、**冲突/版本仲裁**与**分级拒答提示**做成可复跑、可独立核验的标准化工作流，具有直接的科研工程与实验室知识管理价值。

---

## 好作品

本项目交付纯 UTF-8 文本、零外部依赖（Python 3.10+ 标准库）的科研知识库问答 Skill —— **`scikb-trace`**（入口为 [SKILL.md](SKILL.md)）。

### 核心流程与技术实现

1. **六维资料盘点、去重与版本图构建（`scripts/index_kb.py`）**：
   - 遍历目标知识库并隔离控制文件（`case.json`、`task.md`、`metadata_registry.json`），解析 `.md`/`.txt`/`.tex`/`.json`/`.xml`/`.csv`/`.tsv` 及可选 `.pdf`（仅在本地解析库真实提取出页面文本时才置 `pdf_page_available=true`）。
   - 对每个文件计算 SHA-256 哈希，自动聚类镜像副本（`duplicate_clusters`）并保留唯一 `canonical_doc_id`；结合文件名标记、YAML/JSON/XML 元数据与 `VERSION_NOTES.md` 管理注记构建有向版本链（`active` / `superseded` / `deprecated` / `draft` / `archived`）。
   - 将权限受限（OS `PermissionError`、`.restricted` 或注册表标记）、空文件、编码损坏、格式解析错误及无文本扫描 PDF 完整记录至 `failure_and_recovery` 与 `recovery_actions`，保证不中断整体盘点且不把未完成写成完成。
   - 生成按真实坐标切分（`line_range`、`paragraph_id`、`json_path`、`xml_xpath`、`csv_row`、`pdf_page`）的块索引与 BM25/TF-IDF 统计索引（`kb_index.json`）。

2. **混合词法/元数据检索与多跳扩展（`scripts/retrieve_kb.py`）**：
   - 融合 BM25（$k_1=1.5, b=0.75$）、TF-IDF 余弦相似度、中英文及化学式/批号双语分词、精确标识符加权、标题/章节元数据匹配，并支持版本策略（`active_first` / `active_only` / `all`）及扩展名/目录/版本/标签过滤。
   - 支持 `--hops 2` 多跳扩展：从 Hop-1 高分片段中自动提取跨文档引用（如规格文件名、样本批号等桥接词）发起 Hop-2 检索；同时比对不可读/受限文档的标题与路径，在 `relevant_inaccessible_docs` 中提前预警。

3. **逐句引文锚定、冲突保留与严格拒答打包（`scripts/package_answer.py`）**：
   - 读取 Agent 按 `references/qa_protocol.md` 产出的 `qa_draft.json`，对每条 `claim`、每段 `multi_hop_chain` 及每条 `conflict` 的引文执行 `(doc_id, locator)` 原文子串逐条校验。
   - 自动拦截并隔离编造引文、非 PDF 伪造 `pdf_page` 以及在 `active_current` 查询中偷用 `deprecated`/`superseded` 版本作为现行结论的条目至 `rejected_ungrounded_items`。
   - 强制保留未解决的跨文档矛盾（自动将误标为 `answered` 的未决冲突升级为 `answered_with_conflict`）；若校验后无有效现行引文支撑，自动触发严格拒答（`insufficient_evidence`、`permission_restricted`、`unreadable_or_missing`、`deprecated_only`），输出 `abstention_reason` 与 `what_is_missing`。
   - 动态对齐 `/input/case.json` 中的 `output_contract` 字段，输出 `result.json`、`inventory_manifest.json` 与 `qa_report.md`。

4. **15 项独立不变量校验门禁（`scripts/validate_output.py`）**：
   - 围绕必需 Schema、动态 `output_contract`、六维盘点完整性、SHA-256 哈希一致性、去重完整性、无环版本链、受限/失败诚实记录、100% 原文引文落地、禁伪造 PDF 页码、论断引文完备性、过期版本护栏、多跳链递增有效性、冲突保留、严格拒答要求及无 `NaN`/占位符共 15 项规则进行独立审计并生成 `validation_report.json`。

### 适用条件与边界

- **适用**：多目录混合格式科研资料盘点、带版本控制与多跳溯源的问答、跨文档数值/结论冲突审计与缺证拒答。
- **不适用/边界**：纯图像扫描 PDF 需先由环境 OCR 工具生成文本层；对权限受限文件或知识库外信息，本 Skill 严格拒答并列出恢复建议，不作推测补全。

---

## 好效果

> **诚实声明**：官方平台的 3 个固定评测案例及基础 Agent / 白板对比由评测平台统一运行生成，本提交不包含任何预制正式答案或臆造的平台得分。以下仅报告在本提交包内**真实执行的离线自动化测试与合成样本验证结果**。

### 离线全链路自测结果（`python -B -X utf8 tests/run_self_tests.py`）

在内置合成科研知识库（`examples/sample_library/`，含 9 份跨目录 `.md`/`.json`/`.xml`/`.csv`/`.restricted` 文件、1 组 SHA-256 镜像副本、1 条 `v1_deprecated -> v2_active` 取代链、1 处跨文档 `FE_C2H4` 矛盾与 1 份受限资产）及异常夹具上执行全部 9 组测试：

- **`test_1_inventory_dedup_and_versions`**：正确输出 6 维盘点、`1` 组副本聚类（`SOP_catalyst_prep_v2_copy.md -> DOC-005`）、版本取代边（`DOC-005 -> DOC-004`）及受限文件记录（`DOC-007`）。
- **`test_2_hybrid_retrieval_bilingual_and_multihop`**：验证中英文双语检索、元数据过滤（`.xml`）、受限文件命中预警以及 2-hop 从 `SOP_catalyst_prep_v2_active.md` 自动桥接至 `Characterisation_Spec_2026.json`。
- **`test_3_answerable_and_multihop_packaging`**：端到端完成 Q1–Q5 打包并全部通过 **15/15** 项独立校验（`error_count = 0`、`rejected_ungrounded_items = 0`）。
- **`test_4_conflict_detection_and_preservation`**：将误标为 `answered` 的 `61.2%` vs `47.5%` 未决冲突自动修正为 `answered_with_conflict`，完整保留双方原文坐标。
- **`test_5_strict_abstention_protocols`**：验证仅存在过期版本（`deprecated_only`）与无文本扫描 PDF（`unreadable_or_missing`）时的强制拒答与缺口说明。
- **`test_6_hallucination_and_stale_version_quarantine`**：注入编造引文、非 PDF 伪造 `pdf_page` 与过期 `v1` 引用后，全部被隔离至 `rejected_ungrounded_items` 并自动降级为 `insufficient_evidence` 拒答。
- **`test_7_malformed_and_empty_kb`**：空目录返回 `status: "failed"`；混合损坏 JSON/XML、0 字节文件与非 UTF-8 二进制流时返回 `status: "partial"`，有效文档仍可正常检索且无未捕获异常。
- **`test_8_validator_catches_all_tamper_modes`**：8 类人工篡改（缺契约字段、篡改引文、伪造页码、隐瞒受限文件、泄露占位符、缺口字段为空、冲突伪装已答、现行回答偷用过期版本）均被 `validate_output.py` 检出并判为不通过。
- **`test_9_package_hygiene`**：确认提交包全部为 28 个纯 UTF-8 文本文件（总计约 175 KB），无 `__pycache__`/`.pyc`/二进制/软链接/密钥，文件数与体积均符合平台与项目限制。
