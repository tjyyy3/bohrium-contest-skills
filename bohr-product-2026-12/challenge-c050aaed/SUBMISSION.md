# 提交说明：阅读批注与知识沉淀（challenge-c050aaed）

## 好任务

科研人员在精读文献时产生的批注常分散在 PDF 高亮与页边批注、Markdown/TXT 笔记、JSON/Zotero 导出、HTML 网页剪藏以及 DOCX 批注中。一旦脱离原文件，页码、坐标、颜色语义、版本关系与上下文边界就会丢失，导致“批注退化为无法回溯的摘抄”、跨版本批注分裂以及基于单个高频词的错误关联。

本 Skill 围绕“盘点与版本治理—多载体批注提取—结构化知识卡—可解释关联与冲突记录—多维度检索”闭环，确保每条知识论断都可回溯至原文件哈希、页码/行号/包围盒与原文逐字片段，并对未读页、无文本层扫描件、低置信度 OCR 与损坏文件保持诚实边界。

## 好作品

- **Skill 入口与流程**：`SKILL.md` 定义了输入读取顺序、工作流、反幻觉与未读边界规则、CLI 参数与 `result.json` 输出契约；`schemas/result_schema.json` 与 `schemas/knowledge_card_schema.json` 给出结构约束。
- **核心离线脚本（Python 标准库优先，无外部强依赖，不使用预制答案）**：
  - `scripts/doc_inventory.py`：递归盘点输入目录（不跟随符号链接）、计算 SHA-256、检测空文件/加密或损坏 PDF/畸形 JSON/损坏 DOCX、解析行政版本说明与颜色图例、识别完全重复文件并排序版本谱系。
  - `scripts/annotation_parser.py`：支持 Markdown/TXT、JSON/JSONL、HTML（`html.parser`）、DOCX（标准库 `zipfile` + XML 解析批注与高亮）、PDF（优先 `fitz` 按双栏聚类排序阅读顺序并检测无文本层页面，其次 `pypdf`，缺省时退化为标准库流探测并标注未读页）。
  - `scripts/knowledge_card_builder.py`：按受控标签（`claim`/`evidence`/`method`/`conclusion`/`reusable_point`/`limitation`/`open_question`）合成知识卡，保留全部 `provenance_anchors`，合并完全重复副本锚点而不重复建卡。
  - `scripts/link_and_conflict.py`：跨版本校对旧版批注在最新规范版本中的保留/漂移状态；基于多实体共现、显式引用、版本谱系与对立极性建立可解释关联，抑制仅共享单个高频/通用术语的噪声边；保留元数据、版本漂移与论断冲突并生成恢复建议。
  - `scripts/search_engine.py`：构建离线分面索引 `search_index.json`，支持关键词、`--tag`、`--entity`、`--source`、`--color`、`--type`、`--time-from`/`--time-to` 检索，并输出零召回放宽建议与低置信/旧版本命中预警。
  - `scripts/contract_validator.py`：校验顶层字段、`case.json` 中 `output_contract` 字段绑定、无 `null`/`NaN`/`Inf`/占位符、已验证卡片原文引文真实存在于源文件以及诚实状态判定。
  - `scripts/run_pipeline.py`：单入口命令 `python -B -X utf8 scripts/run_pipeline.py --input <输入目录> --output <输出目录>`，产出 `result.json`、`report.md`、`knowledge_cards.json`、`knowledge_cards.md`、`annotations.jsonl`、`search_index.json`、`trace.jsonl` 与 `trace.md`。
- **示例与自测**：`examples/sample_case/` 提供合成演示输入（非正式测评答案），`tests/run_self_tests.py` 覆盖包卫生、示例端到端、空/缺失输入、DOCX 与畸形文件、过度关联抑制、双栏 PDF 与扫描页边界以及检索诊断等 8 项测试。

## 好效果

- **合成示例本地实测（非官方分数）**：运行 `examples/sample_case`（10 个输入文件，含 6 份阅读材料，其中 1 份为故意构造的损坏 PDF 桩文件 `corrupt_appendix_stub.pdf`）：
  - `status` 如实判定为 `"partial"`，`contract_validator.py` 8/8 检查通过（`n_fail = 0`）。
  - 检出 1 组 SHA-256 完全重复副本（`paper_alpha_v2_copy.md` -> `paper_alpha_v2.md`）和 1 组版本演进（`v1` -> `v2`），提取 11 条批注并归并为 8 张知识卡，建立 10 条可解释关联并拦截 3 组噪声候选边，显式记录 3 类冲突（元数据差异、旧版指标漂移、精度提升与失效条件对立）和 5 条恢复建议。
  - 查询演示：`Q1` 与 `Q2` 返回带锚点引文的结果（受损坏 PDF 边界影响标为 `partial_unread_boundary`），`Q3`（超出库范围的外部凭据与付费墙修订）如实标记为 `unsupported` 且不编造引文；`search_engine.py --query "GraphRAG" --tag limitation` 精确命中 `KC-0006`（`ANN-0009`，`materials/paper_beta_notes.json` 第 6 页坐标 `[72.0, 410.5, 512.3, 448.2]`）。
- **与无 Skill 基线及局限说明**：本包未运行官方平台隐藏 3 案例及无 Skill 基线对照，因此不宣称官方评测分数；所有本地验证均在纯离线合成数据与临时目录上完成。在无 `PyMuPDF`/`pypdf` 的环境中，PDF 解析会诚实退化为标准库探测并将页面列入 `unread_boundaries`；图像扫描件的 OCR 文字识别需外部 OCR 工具前置输出，本包不编造未提取文本。
