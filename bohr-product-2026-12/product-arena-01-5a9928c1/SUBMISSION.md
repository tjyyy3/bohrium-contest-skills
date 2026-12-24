# 科研文献可核验翻译 Skill 提交说明（`product-arena-01-5a9928c1`）

## 好任务

科研论文翻译与通用文本翻译的本质差异在于：**通顺远远不够，可核验的科学准确性才是底线**。在真实科研阅读场景下，基础通用 Agent 直接翻译长篇论文时高频暴露四类系统性失效：

1. **术语漂移（术语不稳）**：即使在提示词中要求保持术语一致，基础 Agent 在标题、摘要、正文、图注、表格与结论之间仍频繁出现同一术语多译（如 `confidence interval` 混译为“置信区间/可信区间”，或同一方法名在图注与结论中变体漂移），且无法自动回检。
2. **结构错位与漏译（段落不全）**：面对多页、双栏排版的真实 PDF，跨页断词、跨页续段与页眉页脚干扰极易造成漏段、重复段或只给大意式压缩改写，译文与原文失去一一对应定位。
3. **关键事实与逻辑失真（关系不准）**：公式下标/符号被悄悄改动、参考文献编号（`[1-3]`、`\cite{...}`）或图表索引（`Fig. 2a`、`Eq. (3)`）丢失、数值与量纲出错（如 `mg/mL` 误作 `mg/L`）、以及**否定词丢失/反转**（`did not significantly increase` 漏翻否定）、**限定条件遗漏**（`unless`、`only if`、`respectively`）和**谨慎语气过度断言**（`may suggest` 被夸大为“证明了”）。
4. **不可复核与静默编造（不可核验）**：遇到扫描页缺文字层、图片公式/表格、编码损坏或元数据标签错误时，基础 Agent 往往含糊带过甚至补造内容，而非显式标注定位与不确定性。

解决这四个痛点，能够让科研人员真正把 AI 译文用于精读、审稿、写综述与引用核对，而不是把省下的翻译时间全部耗费在逐行排雷上。

---

## 好作品

本作品交付一个**纯标准库驱动、完全离线可验证、可直接挂接 Harbor / DeepSeek Harness 运行**的科研文献翻译 Skill（`SKILL.md` + 7 个模块化 Python 脚本 + 4 份规范文档 + 可复用模板与最小示例）。

### 核心流程（6 步闭环）

1. **输入契约与真实文件探测（`pipeline.py inspect`）**：读取 `/input/case.json` 与 `/input/task.md`，自动解析 `case_id`、`output_contract` 必需字段/文件、内嵌术语表及真实源文件路径，坚持“实际输入文件优先于领域标签”。
2. **多格式解析、跨页接续与受保护标记掩码（`ingest_segment.py`）**：
   - 支持 `.pdf` / `.md` / `.txt` / `.tex` / `.json` / `.csv`；针对 PDF 实现多级降级解析（PyMuPDF 双栏坐标排序 → `pypdf` → `pdftotext`），对低质量/扫描页自动触发 `pdftoppm + tesseract` OCR 回退；若 OCR 不可用则保留 `[UNREADABLE_SCAN]` 占位而绝不编造。
   - 自动剥离跨页重复页眉/页脚/页码（并记录于 `filtered_artifacts`），自动拼接跨页断词与跨页未完结段落，同时保留双页溯源 `pages: [p1, p2]` 与 `cross_page_merged: true`。
   - 对每段分配唯一 `seg_id`、块类型（`title`/`abstract`/`heading`/`paragraph`/`figure_caption`/`table_caption`/`table`/`equation_block`/`reference`）、句子切分和可逆掩码（`⟦EQ_001⟧`、`⟦MATH_001⟧`、`⟦CIT_001⟧`、`⟦CODE_001⟧`、`⟦URL_001⟧`）。
3. **术语抽取、优先级合并与全篇锁定（`glossary_engine.py`）**：
   - 自动挖掘缩写定义（`full phrase (ACRONYM)`）、公式符号定义、连字符复合术语与高频技术短语；按严格优先级 `case > user > extracted > starter` 合并（内置 `templates/starter_glossary.json` 仅激活源文中实际出现的条目）。
   - 按语义边界与字数预算构建带上下文尾句（`prev_context_tail`）与局部锁定术语表（`active_glossary`）的翻译数据包（`translation_packets.json`），解决长文指代消解与上下文预算控制。
4. **受约束分段翻译与增量落盘**：Agent 逐包翻译并实时写入 `/app/work/translations.json`，遇到异常或不确定项严格使用 `references/uncertainty-and-exceptions.md` 定义的 9 类标准标签（如 `[UNRESOLVED_TERM]`、`[OCR_LOW_CONF]`、`[VISUAL_ONLY_FORMULA]`、`[SOURCE_TRUNCATED]` 等）。
5. **标记无损还原、双语对齐渲染与 7 轴确定性核验（`align_render.py` + `qa_audit.py`）**：
   - 无损还原公式/引用/代码/URL 掩码，生成段落级与句子级双语对照（`bilingual.md`、`alignment.json`）。
   - 执行 7 轴自动审计：段落完整性与防摘要压缩检测、全篇锁定术语一致率与禁用词检测、公式与特殊符号一致率、数值与单位量纲一致率、引用与图表编号一致率、否定/限定/让步/谨慎语气逻辑线索核验、以及溯源与异常标签合规性；输出量化报告 `qa_report.json` 与按 `CRITICAL / MAJOR / MINOR` 分级的人工确认清单 `review_checklist.md`。
6. **契约校验与诚实状态守卫（`validate_contract.py`）**：动态核验 `/app/output/result.json` 是否覆盖 `case.json` 的 `output_contract`、无 NaN/Inf、无占位符与未还原掩码，且在存在未解决 `CRITICAL` 问题或不可读页面时禁止虚报 `status="success"`。

### 输入输出与适用条件

- **输入**：科研论文文件（`.pdf` / `.md` / `.txt` / `.tex`）、可选自定义术语表 JSON、Harbor `/input/case.json` 与 `/input/task.md`。
- **输出**：`/app/output/result.json`（含 `case_id`、`status`、`sources`、`summary`、`glossary`、`aligned_segments`、`uncertainty`、`change_records` 及动态 `output_contract` 字段）、`bilingual.md`、`alignment.json`、`glossary.json`、`qa_report.json`、`review_checklist.md`。
- **适用条件**：纯 Python 3.10+ 标准库即可运行全部核心流程（零外部依赖）；PDF 解析与扫描页 OCR 会在 Harbor 运行环境中自动调用预装的 `pymupdf`/`pypdf`/`pdftotext`/`pdftoppm`/`tesseract`。

---

## 好效果

说明：以下仅报告在本地离线环境中**真实执行**的自动化测试与可控对照消融结果（命令：`python -B -X utf8 tests/run_self_tests.py`），绝不包含或虚构平台隐藏的 3 个正式案例评测分数。

### 1. 离线全量自测结果（10/10 PASS）

| 测试项 | 验证场景 | 实测结果 |
|---|---|---|
| `test_01_normal_end_to_end_cli` | 端到端 CLI（`prepare` → 掩码翻译 → `finalize`） | `PASS`（6/6 段全覆盖，6 项保真率均 100%，`contract_valid=true`） |
| `test_02_formula_heavy_masking_and_mutation_detection` | 公式/科学计数法/LaTeX 引用掩码还原 + 篡改检测 | `PASS`（正常译文 `PASS`；人工篡改公式、单位、引用与表编号时精准捕获 4 类告警） |
| `test_03_cross_page_stitching_and_header_filtering` | 3 页跨页断词合并、跨页续段拼接与重复页眉/页码过滤 | `PASS`（过滤 6 处页眉/页码并留档，准确合并 2 处跨页段并保留 `[1,2]`/`[2,3]` 页码溯源） |
| `test_04_bilingual_mixed_input` | 中英混排 + 行内代码标识符 | `PASS`（正确识别 `mixed=true` 并标记 `[MIXED_LANGUAGE_KEEP]`，无误报） |
| `test_05_ablation_baseline_failures_vs_skill_repair` | 未核验基线译文 vs. Skill 核验修复对照 | `PASS`（见下表） |
| `test_06_malformed_truncated_unreadable_and_honesty_guard` | CID/UTF-8 损坏、不可读扫描页、掩码泄漏与虚报状态拦截 | `PASS`（损坏标 `[SOURCE_TRUNCATED]`，扫描缺页诚实降级 `partial`，契约校验器拦截 3 类违规） |
| `test_07_empty_and_missing_inputs` | 空文件与缺失路径 | `PASS`（零编造，诚实输出 `status="cannot_determine"` 且通过契约校验） |
| `test_08_dynamic_case_json_output_contract` | 动态 `/input/case.json` 必需字段、必需文件与内嵌术语表 | `PASS`（缺省自定义字段/文件时拦截 3 项错误，补齐后通过） |
| `test_09_package_hygiene` | 提交包规范（纯 UTF-8 文本、无二进制、无 `__pycache__`、体积与文件数限制） | `PASS`（21 个纯文本文件，总计约 205 KB，单文件最大约 31 KB） |
| `test_10_table_and_caption_fidelity` | 表格标题与 Markdown 表格单元格数值/单位保真 | `PASS`（正常译文 `PASS`；篡改表内数值 `93.8 -> 98.3` 即刻触发 `NUMERIC_MISMATCH`） |

### 2. 可控对照验证（`test_05`：基线典型错误译文 vs. Skill 审计修复后）

在同一篇含标题、摘要、公式、引用、图注与结论的合成文献上，对比未加载核验闭环的典型基线译文（含术语漂移、禁用译名、否定词丢失、限定词遗漏、谨慎语气过度断言、数值/引用篡改）与按 Skill 清单逐项修复后的输出：

| 指标 | 未核验基线译文 | Skill 核验并修复后 |
|---|---:|---:|
| QA 综合判定 | `FAIL_CRITICAL`（检出 14 项问题） | `PASS`（0 项问题） |
| 锁定术语一致率（`glossary_consistency_rate`） | `33.33%` | `100.00%` |
| 数值保真率（`numeric_fidelity_rate`） | `60.00%` | `100.00%` |
| 引用与图表编号一致率（`citation_fidelity_rate`） | `33.33%` | `100.00%` |
| 否定/限定/语气逻辑线索保留率（`logic_cue_retention_rate`） | `0.00%` | `100.00%` |

### 3. 诚实局限性与边界说明

1. **尚未运行平台 3 个正式隐藏案例**：本提交仅包含离线单元测试与合成对照，正式增益须以平台 Harbor + DeepSeek Harness 对 3 个固定案例的实际对比结果为准。
2. **PDF 双栏与 OCR 依赖运行时外部工具**：本机离线测试未内置二进制 `.pdf` 测试样本（受提交包纯文本限制）；PDF 坐标分栏解析与扫描页 OCR 路径已在 `ingest_segment.py` 实现并做降级保护，具体提取效果取决于 Harbor 容器内预装的 `pymupdf`/`pypdf`/`pdftotext`/`pdftoppm`/`tesseract` 版本与原稿扫描清晰度。
3. **逻辑线索核验基于规则启发式**：`qa_audit.py` 对否定、限定（`only if`/`unless`/`respectively`）、让步与谨慎语气的检查基于中英词汇表模式，能高效拦截高频漏译与极性反转，但在极少数意译表达（如双重否定转肯定）下可能产生保守告警，需由 Agent 或人工结合 `review_checklist.md` 复核确认。
4. **图像型公式与复杂合并单元格表格**：若原 PDF 中的公式或表格仅为位图且 OCR 无法可靠还原，本 Skill 坚持诚实标注 `[VISUAL_ONLY_FORMULA]` / `[VISUAL_ONLY_TABLE]` 而非猜测补造。
5. **未附带 `GITHUB_URL.txt`**：本次仅在本地离线工作区构建提交包，未执行 `git push` 或创建公开 GitHub 仓库，因此未虚构 `GITHUB_URL.txt`。

