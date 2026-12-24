# 论文转学术 PPT Skill 提交说明（`ppt-c7b80f0d`）

## 好任务

学术论文是连续线性叙述，而学术汇报 PPT 是“一页一主张、图表与证据挂钩、在给定模板与时长约束下可讲可放映”的离散表达。在科研汇报与论文交流中，基础通用 Agent 直接将论文转为 PPT 时最常出现五类导致产物无法进入真实科研流程的失效：

1. **主线丢失与段落搬运**：按论文摘要与章节顺序直接切段贴页，缺乏“问题—缺口—核心方法—关键证据—限制与结论”的汇报叙事骨架。
2. **证据错位与事实混淆**：页面引用的 `Fig. N` / `Table N` 编号与正文脱节甚至指向不存在的图表；把架构示意图（schematic）当成定量实验结果宣讲；或把基线/他人结果混同为本文贡献，并在搬运中改动数值与单位。
3. **版面崩坏与模板冲突**：长句硬塞入窄文本框导致溢出页面或被缩成不可读字号，图文/表格与页脚相互重叠，或者直接覆盖机构/会议给定 `.pptx` 模板的母版、配色、占位符与页脚规范。
4. **讲稿缺失或复读机化**：缺少演讲备注，或把页面要点原封不动复制到 `speaker_notes`，丧失过渡提示、实验条件限定与问答补充证据的作用。
5. **渲染不可复核与异常静默编造**：遇到加密 PDF、扫描缺字页、纯位图公式/图表或环境缺少字体/渲染器时强行补造，而不做显式异常定位与诚实状态降级。

解决上述问题能够让科研人员直接得到“主线清楚、每页可回溯原论文定位、在真实模板下可编辑且经版面/证据校验”的汇报演示文稿，显著减少人工逐页核对和重排的时间成本。

---

## 好作品

本作品构建了一套完全离线可验证、适配 Harbor / DeepSeek Harness 运行契约（`/skills/weekly-skill`、`/input/case.json`、`/app/work`、`/app/output/result.json`）的 `paper-to-academic-ppt` Skill，包含 `SKILL.md`、4 个核心 Python 模块（均设置 `sys.dont_write_bytecode = True`）、Schema 规范、最小示意用例与离线自测套件。

### 核心流程（双命令闭环）

1. **命令 1：输入契约、论文结构与模板探测（`scripts/intake_paper_and_template.py`）**
   - 解析 `/input/case.json` 与 `/input/task.md`，自动抽取 `case_id`、动态 `output_contract` 必需字段与文件、受众/时长/页数上限（`max_slides`）及目标 `.pptx` 文件名。
   - 对论文执行多级解析（`.pdf` 支持 PyMuPDF 双栏阅读序排序与嵌入式/区域图表裁剪 → `pypdf` → `pdftotext` → `pdftoppm + tesseract` OCR 回退；同时支持 `.md` / `.txt` / `.tex` / `.csv`），生成带 `[pN:Lk]` 行号定位的文本切片与 `paper_structure.json`（章节、`Fig. N`/`Table N` 索引、示意图提示及逐页数值索引）。
   - 对 `/input/` 中的 `.pptx` 模板或起始演示文稿执行纯标准库 OOXML 结构探测（`ooxml_pptx.inspect_pptx`），提取幻灯片尺寸、母版/版式占位符边界、主题配色/字体及现有页内容，并调用 `fc-list` 校验缺失字体。
2. **页面叙事与证据规划（`/app/work/deck_plan.json`）**
   - Agent 依据 `/app/work/source_index.md` 与 `extracted_sources/*.txt` 编写页级规划：每页锁定单一 `claim_title`、受密度预算约束的 `bullets`、关联论文图表或原生表格、非复读式 `speaker_notes`（过渡/强调/条件边界/问答备忘）及带原文摘录的 `evidence_anchors`。
3. **命令 2：双引擎生成、预览渲染与确定性审计（`scripts/build_and_audit_deck.py` + `scripts/ooxml_pptx.py` + `scripts/validate_output.py`）**
   - **双引擎可编辑 PPTX 生成与模板适配**：优先使用 `python-pptx`，同时内置完整的**纯标准库 OOXML `.pptx` 写入与模板保留引擎（`--engine stdlib`）**，即使离线环境无 `python-pptx` 也可产出合规可编辑的 `.pptx`，支持 `clean_master`、`from_template` 与 `adapt_starting` 三种模式；当模板仅提供单个内容占位符而页面需要图文/表并列时，自动分栏重排并记录 `layout_adaptation`。
   - **真实预览渲染与诚实回退**：检测环境中的 LibreOffice `soffice` 与 `pdftoppm` / `fitz`，可用时输出 `/app/output/previews/*.pdf` 与逐页 `*.png`；不可用时诚实写入 `render_status: "tool_unavailable"` 及 `uncertainty`，绝不伪造预览文件。
   - **确定性全量审计与契约门禁（`--strict`）**：检查 OOXML 完整性与可编辑性、页数上限、文本框溢出（`TEXT_OVERFLOW`）、形状越界与重叠（`SHAPE_OVERLAP`）、最小字号、原文锚点与 `Fig. N`/`Table N` 索引存在性（拦截虚构图表编号）、数值一致率、示意图误作实验结果（`SCHEMATIC_AS_EXPERIMENTAL_DATA`）、讲稿复读率（`SPEAKER_NOTES_REPETITIVE`）以及动态 `output_contract` 和诚实状态联动。

### 输入输出与适用条件

- **输入**：`/input/case.json`、`/input/task.md`、论文原文（`.pdf`/`.md`/`.txt`/`.tex`）及可选 `.pptx` 模板或起始文稿、补充图表图片。
- **输出**：`/app/output/<output_pptx_name>`（可编辑 `.pptx`）、`evidence_map.{json,md}`、`render_and_version_report.json`、`validation_report.json`、`qa_report.md`、`result.json` 及可选 `previews/*.{pdf,png}`。
- **适用条件**：核心抽取、OOXML 生成、版面几何与证据审计均不依赖外部网络；PDF 解析与预览渲染可按运行环境工具自动增强或诚实降级。

---

## 好效果

说明：以下仅报告在本地离线环境中实际运行 `python -B -X utf8 tests/run_self_tests.py` 的可复核测试结果，不包含也绝不虚构平台隐藏 3 个正式案例的评测分数。

### 1. 离线自测全量结果（`8/8 PASS`）

| 测试项 | 覆盖场景 | 实测结果 |
|---|---|---|
| `test_01_end_to_end_python_pptx` | `paper.md` + 内嵌图表 PNG + 原生表格，经双命令流生成并严格审计 | `PASS`（5 页 `python-pptx` 成稿，0 CRITICAL / 0 MAJOR） |
| `test_02_pure_stdlib_ooxml_fallback` | 强制 `--engine stdlib` 纯标准库 OOXML 引擎生成 `.pptx` 并由 `python-pptx` 回读验证 | `PASS`（纯标准库生成含图/表/讲稿的 5 页 `.pptx`，可正常打开编辑） |
| `test_03_template_and_starting_deck_adaptation` | 含 6 页旧稿的 `starting_deck.pptx` 与模板模式在 `python-pptx` 及 `stdlib` 双引擎下的保留适配与裁剪 | `PASS`（保留母版/主题并安全重排单占位符，双引擎均 5 页通过） |
| `test_04_pdf_two_column_and_figure_extraction` | 双栏学术 PDF 阅读序解析、内嵌图像提取及自动嵌入成稿 | `PASS`（正确提取双栏正文与图 2 位图并生成通过校验的 `.pptx`） |
| `test_05_ablation_and_trap_detection` | 对照拦截常见科研 PPT 失效陷阱与版面冲突 | `PASS`（精准检出 `SLIDE_COUNT_EXCEEDED`、`PHANTOM_FIGURE_OR_TABLE_REF`、`UNGROUNDED_NUMBER`、`SPEAKER_NOTES_REPETITIVE`、`SCHEMATIC_AS_EXPERIMENTAL_DATA`、`TEXT_OVERFLOW`、`SHAPE_OVERLAP`，并诚实降级 `status="partial"`） |
| `test_06_encrypted_pdf_and_missing_inputs` | AES-256 加密 PDF 检测与零猜造降级 | `PASS`（不绕过加密，记录 `encrypted_pdf` 并诚实输出 `status="cannot_determine"`） |
| `test_07_dynamic_output_contract` | `/input/case.json` 自定义 `required_fields`、`required_files` 与自定义输出文件名 | `PASS`（缺失自定义字段时拦截 `MISSING_CONTRACT_FIELD`，补齐后通过） |
| `test_08_package_hygiene` | Harbor 提交包白名单后缀、体积、文件数、UTF-8 与元数据校验 | `PASS`（11 个纯 UTF-8 文本文件，总体积 `< 200 KB`，`SKILL.md` 共 `111` 行，无 `__pycache__`、无二进制、无符号链接） |

### 2. 诚实局限性与环境说明

1. **平台 3 个正式隐藏案例尚待平台评测**：本地验证使用合成科研论文与临时 `.pptx`/`.pdf` 夹具，真实对比增益以 Harbor + DeepSeek Harness 在平台 3 个固定案例上的实际运行结果为准。
2. **本地无 LibreOffice `soffice`**：本地 Windows 验证环境未安装 `soffice`，因此 `build_and_audit_deck.py` 诚实记录 `render_status: "tool_unavailable"` 并通过 `ooxml_pptx.inspect_pptx` 与 `python-pptx` 回读完成结构与几何校验；在已预装 `office-renderer` 与 `pdf-render-tool` 的 Harbor 容器中会自动输出 `.pdf` 与逐页 `.png` 预览。
3. **版面溢出与讲稿复读检测基于几何估算与词汇重叠**：`validate_output.py` 的文本框高度估算与讲稿 Jaccard 查重可有效拦截长句溢出和原样照搬，但最终视觉美感仍建议结合渲染后的 `.png` 预览复核。
