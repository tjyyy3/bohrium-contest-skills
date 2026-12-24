# 作品提交说明：科研 PDF 文档解析 Skill（`research-pdf-parser`）

## 好任务

科研文献阅读、综述整理、实验参数比对与知识结构化的第一道瓶颈，是**真实科研 PDF 的高保真版式解析**。相比普通纯文本文档，学术论文 PDF 普遍包含双栏/多栏排版、跨栏标题与跨栏图表、页眉页脚与偏置印刷页码、跨页续表与合并单元格、含希腊字母与上下标的数学公式、脚注、参考文献以及无文字层扫描件或 CID 乱码字体。

基础 Agent 在直接调用常规文本抽取命令（如朴素 `pdftotext` 或纯文本 `pypdf`）时，常面临四类高频失效：
1. **串栏错行（排不对）**：双栏逐行横读导致相邻两栏句子拼接错乱，破坏后续阅读与问答的事实依据；
2. **噪声混入与漏提（提不全）**：页眉、页脚、页码、表格单元格与脚注混入正文段落，软连字符拆断词形；
3. **结构丢失（拆不清）**：章节层级扁平化、表格行列归属与跨页续表断裂、公式上下标与 Symbol 字体希腊字母丢失；
4. **不可复核与静默编造（核不回）**：缺少页码与区块坐标定位，遇到扫描页、图片型表格或 `(cid:xxx)` 乱码时难以准确识别并容易靠猜测补齐。

本作品围绕“**提得全、排得对、拆得清、核得回**”四个核心目标，构建可由 Agent 直接调用的轻量、确定性科研 PDF 文档解析 Skill，为后续学术阅读、问答、翻译与数据核验提供可回溯原文坐标的结构化底座。

## 好作品

### 核心能力与处理流程

本 Skill（`SKILL.md` + `scripts/` + `references/`）封装了一套从文档体检到 Harbor 契约校验的端到端解析工作流：

1. **契约检查与文档体检（`contract_helper.py inspect` + `parse_document.py triage`）**
   - 自动读取 `/input/case.json` 与 `task.md`，识别真实输入文件与全部 `output_contract` 字段；
   - 快速检测 PDF 加密状态、物理页数与印刷页码标签、逐页文字覆盖率与图片覆盖率、CID/PUA/`U+FFFD` 乱码率以及运行环境可用后端。
2. **多后端自适应提取与 OCR 降级链（`scripts/pdf_backends.py`）**
   - 按 `PyMuPDF (fitz)` → `pdftotext -bbox-layout` → `pypdf` → **纯 Python 标准库 PDF 流解析器（零外部依赖兜底）** 顺序自动降级，并支持结构化 JSON/Markdown/纯文本输入；
   - 在 `PyMuPDF` 路径中提取逐 span 字体、字号、基线偏移（用于恢复公式上下标 `^{...}`/`_{...}`）及传统 Symbol 字体希腊字母映射，提取矢量表格框线与图片包围盒；
   - 对无文字层扫描页或高乱码页自动触发 `tesseract` TSV OCR（若环境已安装）并记录词级置信度；若 OCR 不可用或置信度低于阈值，则如实写入 `uncertainty` 并支持通过 `--render-flagged` 导出问题区域 PNG 切片供人工或视觉复核。
3. **版面阅读顺序重建与噪声分离（`scripts/layout_order.py`）**
   - 通过跨页顶部/底部频带指纹识别分离页眉、页脚与印刷页码，保留物理页码 `page` 与印刷页码 `printed_page` 双轨定位；
   - 依据表格包围盒去重，防止矢量表格单元格内容重复混入正文段落；依据底部分隔线与字号/标记规则隔离脚注；
   - 采用**跨栏元素水平分区（XY-Cut）+ 垂直留白直方图分栏检测**重建 1/2/3 栏阅读顺序；结合 `references/symbol_normalization.json` 区分软连字符与复合词连字符（如 `self-consistent`），并对跨栏/跨页未完结句子执行段落续接，同时保留完整多段 `provenance_spans`。
4. **学术结构要素解析（`scripts/structure_extractors.py`）**
   - **元数据**：从首页实证提取标题、作者、单位、摘要、关键词、DOI/arXiv，缺失项统一标记 `not_reported`；
   - **章节层级树**：识别多级数字编号、罗马数字、附录与常见中英文标准章节标题，为正文/表格/公式/图注分配 `section_path`；
   - **复杂表格与跨页续表合并**：提取矢量表格及 Markdown 表格，识别多行表头与跨列属性，同步输出 **Markdown + 含 `colspan` 的 HTML + 结构化 JSON**，自动合并 `Table N (continued)` / `续表` 或同列宽跨页续表并保留逐页来源；当 `Table N` 题注紧邻栅格图且无文本单元格时，准确标记 `image_only_table` 而绝不编造行数据；
   - **公式与特殊符号**：提取带编号（如 `(1)`）与高数学密度公式块，输出原文与规范化对照及符号清单，对含 CID/PUA/`U+FFFD` 的公式标记 `degraded_glyphs` 与 `math_glyph_loss`；
   - **图表题注与参考文献**：提取图注、子图标签 `(a)/(b)` 与邻近图像 bbox；解析参考文献条目及 DOI，关联正文引用 `[1]`/`[1–3]`。
5. **独立保真度审计与契约输出校验（`scripts/fidelity_audit.py` + `scripts/contract_helper.py`）**
   - 自动审计页码与 bbox 溯源覆盖率、乱码率、页眉页脚泄漏数、栏序单调性及不确定性声明完整性；
   - 自动组装 `/app/output/result.json`（保留 `case_id`、全部 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`），并执行严格校验（禁止 `NaN`/`Infinity`、禁止 `TODO`/`placeholder` 占位符、状态与不确定性一致性检查）。

### 最小调用方式

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B -X utf8 "$SKILL_DIR/scripts/parse_document.py" parse \
  --input /input/paper.pdf --out-dir /app/work/parsed --ocr auto --render-flagged --write-tables
python3 -B -X utf8 "$SKILL_DIR/scripts/contract_helper.py" assemble \
  --case /input/case.json --parsed /app/work/parsed/parsed_document.json --out /app/output/result.json
python3 -B -X utf8 "$SKILL_DIR/scripts/contract_helper.py" validate \
  --case /input/case.json --result /app/output/result.json
```

### 适用条件与边界

- **适用场景**：英文、中文及中英混排科研论文 PDF（单栏/双栏/三栏、矢量表/跨页续表、含基础数学公式与文献引用），以及需在扫描件、乱码字体、加密文件下诚实标注边界的自动化阅读工作流。
- **已知边界**：复杂二维排版的嵌套分式/大型矩阵公式无法仅凭 PDF 字符流恢复完整 LaTeX AST，遇到字符映射损坏时会如实标记 `math_glyph_loss` 并建议渲染高 DPI 截图复核；纯扫描页的文字转录质量依赖运行环境是否具备 `tesseract` 及图像清晰度，未安装 OCR 时明确报告 `ocr_unavailable` 而不猜测内容。

## 好效果

本提交包**不包含任何官方隐藏测试集或虚构的榜单分数**；正式 3 案例基础 Agent 与 Skill Agent 的公平对照由评测平台统一运行并记录。

为确保交付质量与可复用性，我们内置了完全离线、可重复执行的自测套件 `tests/run_self_tests.py`（在临时目录动态生成合成 PDF 并在结束后清理，提交包内不含任何二进制文件），通过 `python -B -X utf8 tests/run_self_tests.py` 验证了 **9 组端到端测试**：

1. **双栏科研论文综合解析（正常样本）**：正确剥离跨页重复页眉/页脚（正文泄漏数为 `0`），记录物理页码（1, 2）与印刷页码（101, 102）偏移，完成软连字符还原（`interleav-\ning` → `interleaving`）并保留复合词（`self-consistent`），无缝续接跨栏句子并保留双 span 坐标，恢复嵌套章节树、合并跨页续表 `Table 1`（p.1 + p.2 共 3 行数据，同步输出 Markdown/HTML/JSON）、还原 Symbol 字体希腊字母（`Δ, α, β`）与基线偏移上下标（`^{2}, _{1}`），提取图注子图 `(a, b)`、脚注与参考文献 DOI，页码与 bbox 溯源覆盖率均达 **100%**。
2. **乱码字体与图片型表格审计**：准确检出 `(cid:xxx)` 乱码与公式符号缺失（`cid_garbled_font`、`math_glyph_loss`）及图片型表格（`image_only_table`），拒绝编造表格数据，自动将状态置为 `partial` 并生成问题区域验证截图。
3. **纯扫描件 PDF 处理**：自动归类为 `scanned_no_text`，在无 `tesseract` 环境下诚实报告 `scanned_no_text_layer` 与 `ocr_unavailable`，正文块为 `0`（零幻觉）。
4. **加密 PDF 异常处理**：安全拦截加密文档，返回 `status = "refused"` 与 `encrypted_pdf` 原因说明，无崩溃。
5. **畸形、截断、空文件与缺失文件**：对 0 字节文件、非 PDF 伪造后缀及不存在路径均稳定返回 `status = "failed"` 与 `invalid_or_empty_input`。
6. **纯标准库零依赖兜底**：强制 `--backend stdlib` 时可独立解码基础 PDF 内容流提取正文，并诚实附加 `degraded_backend_no_bbox` 警告。
7. **Harbor 契约全链路校验**：验证 `inspect` → `assemble`（含 `partial` 早期检查点与 `completed` 终版）→ `validate` 全流程，并验证校验器可成功拦截包含 `TODO` 占位符的非法输出。
8. **离线合成对照（朴素横排提取 vs 本 Skill）**：在双栏合成论文上，朴素按行横排提取发生了跨栏串读（目标跨栏句无法完整匹配）且正文混入页眉；本 Skill 完整还原跨栏句子、页眉泄漏为 `0`、完整合并跨页表格、恢复公式上下标，并实现 `100%` bbox 溯源（注：此为离线合成样例自检，非平台正式测评成绩）。
9. **提交包合规自检**：验证全部文件均为合法 UTF-8 纯文本，无二进制文件、无 `__pycache__`/`.pyc`、无密钥泄露，文件数量与体积严格满足平台限制。
