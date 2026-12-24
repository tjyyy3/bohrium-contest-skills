# 提交说明：阅读批注与知识沉淀（challenge-c050aaed）

## 好任务

科研人员在精读文献时产生的批注常分散在 PDF 高亮与页边批注、DOCX 批注与高亮、HTML 网页剪藏、Markdown/TXT 笔记以及 JSON/CSV/Zotero 导出中。一旦脱离原文件，页码、坐标、颜色语义、版本关系以及“原文逐字引文 vs 读者个人评注”的边界就会丢失，导致批注退化为无法回溯的摘抄、跨版本批注分裂、重复或冲突笔记被静默覆盖，以及基于单个高频词的过度关联。

本 Skill 围绕“盘点与版本治理—多载体批注提取—严格引文/评注分离与知识卡—跨版本/跨文件校对、可解释关联与冲突保留—主题综合与分面检索”闭环，确保每条知识论断都可回溯至原文件 SHA-256、页码/行号/包围盒与原文逐字片段，并对未读页、无文本层扫描件、低置信度 OCR、加密与损坏文件保持诚实边界。

## 好作品

- **精简纯文本包（14 个 UTF-8 文本文件，零二进制/符号链接/缓存）**：
  - `SKILL.md`：定义 CWD 无关的 Harbor 强制两步命令流（`python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py` 与 `contract_validator.py`）、输入读取顺序、反幻觉与诚实状态规则及输出契约。
  - `scripts/doc_inventory.py`：递归盘点（`followlinks=False`）、SHA-256 计算、格式与加密/XML 完整性探测（PDF 首尾 `/Encrypt` 扫描、DOCX ZIP+XML 校验、JSON/JSONL/CSV 校验）、多格式行政元数据/别名/颜色图例解析（保留冲突不静默覆盖）、完全重复文件归并，以及基于并查集与拓扑排序的显式 `supersedes` 版本谱系解析（含环检测）。
  - `scripts/annotation_parser.py`：支持 Markdown/TXT、JSON/JSONL、CSV/TSV、HTML（`html.parser`）、DOCX（标准库 `zipfile`+XML 含标题路径与上下文）与 PDF（优先 `fitz` 双栏阅读序排序与 QuadPoints 精确取词，其次 `pypdf`，缺省退化为标准库流探测），严格区分 `verbatim_quote`、`reader_commentary`、`tags` 与 `content_role`。
  - `scripts/knowledge_synthesis.py`：规范文件优先的知识卡合成（杜绝重复副本抢占主身份）、跨版本引文飘移校对与跨文件页码核验、抑制单高频通用词的可解释关联（含单文件内多评审冲突笔记保留）、带溯源锚点的主题综合、恢复建议规划，以及支持别名展开、停用词过滤与 IDF 加权的离线分面检索。
  - `scripts/contract_validator.py`：动态解析未知 `case.json` 中的 `output_contract`（支持扁平字段、JSON Schema `properties`/`required`/类型与嵌套点路径）、严格有限 JSON（`allow_nan=False`，拒绝 `null`/`NaN`/`Inf`/占位符）、引文与评注分离校验、源文件逐字溯源校验及诚实状态校准。
  - `scripts/run_pipeline.py`：单入口 CLI，产出 `result.json`、`report.md`、`knowledge_cards.json`/`md`、`annotations.jsonl`、`search_index.json`、`trace.jsonl`/`md`，并内置 `--search-index` 分面查询模式。
- **示例与离线对抗自测**：`examples/sample_case/` 提供最小合成示例（4 个纯文本文件，非正式答案）；`tests/run_self_tests.py` 在临时目录动态构造 `.pdf`（双栏高亮、无文本层扫描页、损坏与加密桩）、`.docx`（正常与损坏）、`.html`、`.csv`、别名/颜色/评审冲突及嵌套 JSON Schema 契约等 11 项全离线测试。

## 好效果

- **本地离线测试与合成示例实测（非官方平台分数）**：
  - 全量 11 项自测与对抗测试 `python3 -B -X utf8 tests/run_self_tests.py` 100% 通过（含包卫生白名单、字节码与 `allow_nan=False` 守卫、`SKILL.md` 行数与两步流校验、引文与评注严格分离、跨文件页码错位检测、显式 `supersedes` 异名归并、字母序靠前副本不抢占规范卡、嵌套 JSON Schema `output_contract` 绑定、坏/加密文件诚实降级与 `NaN`/虚报状态拦截）。
  - 在 `examples/sample_case` 上端到端运行并经 `contract_validator.py` 独立复核 7/7 项全部通过：准确识别 `paper_alpha_v1.md` -> `paper_alpha_v2.md` 版本演进、3 类冲突（元数据标题冲突、旧版指标 `18%`->`27%` 漂移、跨文档 `GraphRAG multi-hop precision` 论断与局限对立）及低置信 OCR 批注（`0.52`）；别名检索 `--source alpha_latest` 精准定位规范版本，自然语言超范围问题 `Q3` 诚实返回 `status: "unsupported"` 且引文为空，零编造。
- **基线与局限说明**：本包未运行官方隐藏 3 案例与无 Skill 基线，因此不宣称官方评测分数。在无 `PyMuPDF`/`pypdf` 环境时 PDF 解析诚实退化为标准库探测并将页面列入 `unread_boundaries`；纯图像扫描页需外部 OCR 工具前置识别，本包不编造未提取文本。
