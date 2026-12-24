# 文献总结与结构化笔记 Skill 提交说明

## 好任务

科研人员在精读论文与整理阅读笔记时，通用大模型给出的通读式摘要往往存在四类高频痛点：

1. **对不上（脱离原文结构）**：套用固定三段式模板压缩全文，打乱论文自身的章节组织与论证承接关系。
2. **留不住（丢失前提与局限）**：只摘录亮眼结论，漏掉数据集版本、实验条件、假设前提与适用边界，导致后续写作或对比时无法判断结论是否成立。
3. **找不回（缺少细粒度出处）**：仅给出笼统的“据本文方法部分”等模糊说明，缺少精确到页码、章节、段落、行号或图表的定位，人工复核成本高。
4. **用不上（难以检索与复用）**：输出为不可检索的长段纯文本，术语缩写与同义词混杂，机器可核验字段与需人工确认的判断混为一谈。

围绕上述问题，本题要求构建一个可离线加载运行的科研阅读与结构化笔记 Skill，在统一固定案例和执行预算下，按论文实际结构输出可核验、可检索、可继续加工的笔记与结构化结果。

## 好作品

本作品（`paper-summaries-and-structured-notes`）面向 Harbor 运行时合约与本地离线复核场景，采用**“程序化材料索引与异常侦测 + 结构对齐受控笔记撰写 + 确定性锚点与合约门禁”**的两命令闭环设计。全部脚本仅依赖 Python 3 标准库（零第三方包依赖、零网络依赖、设置 `sys.dont_write_bytecode = True`），共包含 10 个 UTF-8 文本文件：

1. **Command 1 — 多格式材料解析与结构索引（`scripts/intake_and_index.py`）**：
   - 兼容解析 `/input/case.json` 中的动态 `output_contract`（支持扁平字段映射、`required_fields` 列表、JSON Schema `properties`/`required` 及 `task.md` 中声明的预期输出文件），并隔离领域标签以防按标签脑补内容。
   - 支持 Markdown、TXT、LaTeX、CSV、JSON、YAML 及本地 PDF 提取（优先使用容器内 `pdftotext` 按分页符切分并支持可选 `pdftoppm` + `tesseract` 回退，无外部工具时通过纯 Python PDF 头部与字典检查识别加密权限受限、无文本层扫描件与损坏文件）。
   - 将来源统一索引为带 `[pN:Lk]` 坐标的 `/app/work/extracted_sources/*.txt`，自动提取论文原文章节骨架（`section_chunks.json`）、图表与公式引用清单、缩写与潜在术语冲突、前提条件与局限性线索，并对双栏错序风险（`two_column_order_risk`）、超长论文分块（`ultra_long_paper`）、缺失视觉元素（`missing_visual_elements`）等异常生成高信噪比导览 `/app/work/source_index.md` 与 `result_skeleton.json`。
2. **结构化笔记规范、字段字典与模板（`SKILL.md`、`references/note_schema_and_dictionary.md`、`references/templates.md`、`examples/minimal_example.md`）**：
   - 明确统一锚点格式 `[src: file#pX:LY-LZ]` 及结构化 `provenance` 字段字典，涵盖章节顺序摘要、可横向对比的论文卡片（Paper Card）、去重规范化的知识点条目（Knowledge Units），以及 `machine_verified` 与 `needs_human_review` 的显式分层。
   - 强制执行“零虚构出处、零顺滑补数、冲突双源并列、未报告项单列”的阅读纪律，并提供清晰标注为示意的最小调用示例。
3. **Command 2 — 确定性锚点校验与合约门禁（`scripts/validate_notes.py`）**：
   - 校验 `/app/output/result.json` 的严格有限 JSON（拒绝 `NaN`/`Infinity`）、`case_id` 一致性、动态 `output_contract` 全字段覆盖、交付物存在性（含 Office/图表文件预览提示）及异常情况下的诚实 `status` 约束（例如全盲扫描或加密失败时拦截虚假的 `"completed"` 状态）。
   - 逐条核验交付物正文中 `[src: ...]` 标签与 `result.json` 中 `provenance`/`anchors` 引用的文件名、页码范围、行号边界以及引用原文片段（`quote`/`snippet`）是否真实匹配已读取的原始材料，拦截虚构文件、越界页行号和原文不符的引文；同时检查论文局限与条件保留、知识点重复/矛盾情况，输出 `/app/output/verification_report.json`。

**适用边界**：本 Skill 的脚本层专注于材料结构索引、异常探测与确定性出处校验，不替代大模型本身的跨语言语义理解与学术综合；对于纯扫描图像 PDF（且运行环境无 OCR/视觉能力）或仅存在于图片中的复杂公式/曲线数值，Skill 会如实标记 `ocr_required` 或 `missing_visual_elements` 并置为 `partial` 状态以待人工或视觉工具接管。

## 好效果

本提交严格遵守比赛约定，不编造任何未运行的正式案例分数或对照指标；正式评测结果与基础 Agent/Skill 对照白板由平台在 3 个固定案例上统一运行生成。

在本地离线自测方面，我们编写并运行了独立测试套件 `tests/run_self_tests.py`（所有测试夹具均在临时目录动态生成，不夹带任何正式题目答案），全部测试用例运行通过：

1. **端到端标准科研论文流程测试**：构造多章节 IMRaD 论文（含研究问题、数据集条件、实验参数、主要结果、图表引用与局限性）及问答任务，验证 `intake_and_index.py` 正确保留章节顺序并提取图表/缩写索引，合格输出通过 `validate_notes.py --strict` 门禁。
2. **动态 `output_contract` 适配测试**：验证扁平字段字典、`required_fields` 列表与 JSON Schema 三种合约格式及自定义输出文件名均能准确解析与校验。
3. **PDF 异常与版式风险探测测试**：在临时目录动态构造带文本层 PDF、无文本层扫描件 PDF、带 `/Encrypt` 标记的受限 PDF 及双栏排版错序文本，验证对应异常标签（`ocr_required`、`encrypted_or_restricted`、`two_column_order_risk`）正确触发且状态保持诚实。
4. **超长文分块、中英混合与术语/图表锚点测试**：验证超长文本按章节分块索引、中英文术语缩写冲突检出及 `Figure`/`Table`/`Eq.` 定位记录。
5. **对抗性反幻觉门禁测试**：验证 `validate_notes.py` 对虚构来源文件名、越界页码/行号、引文片段不匹配、`NaN`/`Infinity` 非有限 JSON、缺失 `output_contract` 字段及关键材料不可读却标记 `"completed"` 等情形均能准确拦截报错。
6. **打包与运行卫生自动核查**：验证仓库文件总数、总字节数、允许扩展名白名单、UTF-8 编码、YAML frontmatter、`SUBMISSION.md` 三段标题、`GITHUB_URL.txt` 首行、零 `__pycache__`、零二进制文件、零符号链接及零敏感密钥全部达标。
