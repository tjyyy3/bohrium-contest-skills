# 学术 PPT 模板与格式适配 Skill 提交说明（`ppt-710fbc72`）

## 好任务

在科研汇报、答辩与学术交流场景中，把论文材料或已有演示初稿迁移到指定学术模板，远不止“替换主题色”这么简单。基础通用 Agent 直接处理该任务时，高频暴露五类系统性失效：

1. **假套模板（母版与版式未继承）**：直接把文字粘贴进空白页或仅修改封面与前三页，其余页面仍残留旧母版或脱离占位符，导致后续人工编辑或批量改版失效。
2. **版式溢出与不可读字号**：母版版心与字号变化后，文本框内容超出页边界，或靠把正文压缩到 8–9 pt 的不可读字号硬塞。
3. **图表拉伸变形与图号错位**：将不同长宽比的论文插图强行按容器宽高拉满导致坐标轴和曲线失真，或正文中的 `Fig. X` / `Table Y` 与页面插图脱节。
4. **字体缺失回退与导出不一致**：中英文字体（`<a:latin>` 与 `<a:ea>`）未成对声明，或模板字体在运行环境中缺失，导出 PDF/PNG 时自动回退并打乱换行、分页与对比度。
5. **证据断裂与过程不可复核**：页面结论找不到源论文页行定位，缺少讲稿备注，且无法提供可复跑的契约与导出核验记录。

解决上述痛点，才能交付真正可打开、可继续编辑、图数准确且版式与导出一致的学术汇报产物。

## 好作品

本作品（`academic-ppt-template-adaptation`）面向 Harbor / DeepSeek Harness 运行时合约（`/skills/weekly-skill`、`/input`、`/app/work`、`/app/output`）设计，提供**“契约与双源探测 + 受约束规划 + 双引擎模板套用、多轴审计与导出核验”**的离线可执行工作流，共包含 12 个纯 UTF-8 文本文件，核心脚本支持 `python-pptx` 与纯标准库 OOXML 双路径运行（设置 `sys.dont_write_bytecode = True`，零秘密凭证、零二进制夹具）。

### 关键流程与脚本模块

1. **Command 1 — 输入契约、模板、初稿与源材料探测（`scripts/inspect_and_plan.py`）**：
   - 解析 `/input/case.json` 的动态 `output_contract`（兼容 JSON Schema、字段列表、扁平映射及任务中声明的预期输出文件）与 `/input/task.md` 中的受众、时长、页数、纵横比约束。
   - 自动识别并区分目标模板 `.pptx` 与待适配初稿 `.pptx`，解析母版、版式角色、占位符坐标、主题色与主题字体，结合 `fc-list` 检查缺失字体；对初稿自动审计混用母版、文本框溢出、出界、图形重叠、图片拉伸畸变与缺失备注，并提取内嵌图片至 `/app/work/extracted_media/`。
   - 解析论文源材料（`.pdf`/`.md`/`.txt`/`.tex`/`.json`/`.csv`，支持 PyMuPDF/`pypdf`/`pdftotext` 分页提取与加密/扫描检测），输出带 `[pN:Lk]` 坐标的 `/app/work/extracted_sources/*.txt`、高信噪比导览 `/app/work/intake_brief.md`、`deck_plan_skeleton.json` 与 `result_skeleton.json`。
2. **Agent 语义规划（`/app/work/deck_plan.json`）**：
   - 依据提取的论文主线、图表目录与模板版式清单，规划页级标题、核心主张、精简要点、图表归属、讲稿备注及 `[src: file#pN:Lk]` 证据锚点（适配已有初稿时可从 `deck_plan_skeleton.json` 接续修复）。
3. **Command 2 — 模板继承构建、多轴审计与导出核验（`scripts/build_and_audit_ppt.py` + `scripts/pptx_ooxml.py`）**：
   - 优先使用 `python-pptx`，并在缺库时无缝降级至纯标准库 `zipfile` + `xml.etree.ElementTree` OOXML 引擎：干净移除模板自带样例页及孤立关系后，严格按目标版式与占位符实例化全部页面，同时配置 CJK+Latin 字体对、WCAG 文本对比度检查、阶梯自适应字号（正文不低于 `11 pt`，可选自动分页拆分）、全册页脚与页码一致性及每页演讲备注。
   - 按 `min(box_w/img_w, box_h/img_h)` 居中缩放嵌入图表，保持零长宽比畸变（支持对 `.pdf`/`.svg` 图表在工具可用时自动栅格化）。
   - 执行导出渲染核验（调用 `soffice --headless --convert-to pdf` 与 `pdftoppm`/`pymupdf` 生成 PNG 缩略图并核对总页数与标题保真）；若运行环境未安装 LibreOffice，则在 `uncertainty` 如实记录 `office_renderer_unavailable` 并诚实标记 `status: "partial"`。
   - 输出 `/app/output/result.json`、`evidence_mapping.md` 与 `audit_report.json`，并由 `scripts/validate_output.py` 执行严格有限 JSON、动态契约、OOXML 关系完整性、锚点溯源与防虚报门禁校验。

### 适用条件

- 核心检测、OOXML 解析/生成与契约审计仅依赖 Python 3 标准库即可运行；安装 `python-pptx`、`pymupdf`、`libreoffice`、`pdftoppm`、`fontconfig` 后可解锁完整高 DPI 矢量图转栅格与真实 PDF/PNG 导出渲染闭环。

## 好效果

本提交严格遵守题目规定，不编造任何未运行的正式评测案例分数或对照指标；正式评测结果与基础 Agent/Skill 对照以平台在 3 个固定案例上的实际运行为准。

我们在本地离线环境编写并执行了 `tests/run_self_tests.py`（所有测试 `.pptx`/图片/PDF 夹具均在临时目录动态生成，命令：`python -B -X utf8 tests/run_self_tests.py`），全部离线验证项均已通过，覆盖：

1. **论文 + 模板端到端生成（`python-pptx` 引擎与纯标准库 OOXML 双引擎对照）**：验证两种引擎生成的可编辑 `.pptx` 均 100% 继承目标模板母版与占位符、无孤立或损坏关系、所有嵌入式非正方形插图长宽比畸变率为 `0.0%`、全册页脚/页码/演讲备注与源证据锚点完整。
2. **问题初稿迁移到新模板（`starting_deck` → `target_template`）**：构造含混用母版、严重拉伸图像（>40% 畸变）、溢出长文本、微小字号（7 pt）及缺失备注的待修复初稿，验证 `inspect_and_plan.py` 准确检出全部缺陷，迁移重建后 100% 统一为目标单母版且图像畸变归零。
3. **动态 `output_contract` 与自定义字段/文件名适配**：验证 JSON Schema / `required_fields` 列表 / 自定义 `.pptx` 与 `.pdf` 路径解析及 `extra_fields.json` 合并校验通过。
4. **异常输入与防虚报门禁测试**：验证空输入、加密 PDF（`/Encrypt`）与缺失模板回退时诚实输出 `status: "failed"` 或 `"partial"` 及明确 `uncertainty`；验证 `validate_output.py` 拦截非有限 JSON（`NaN`）、占位符文本（`TODO`/`TBD`）、缺失契约字段及无渲染依据却虚报 `status: "completed"` 等违规情况。
5. **打包与运行卫生自检**：验证提交包文件数、总字节数、允许扩展名白名单、UTF-8 编码、`SKILL.md` frontmatter、`GITHUB_URL.txt` 首行、`SUBMISSION.md` 三段结构、零 `__pycache__`、零二进制文件与零符号链接全部合规。

**已知边界**：当前本地测试机未安装 `soffice`（LibreOffice），因此本地离线自测中导出渲染阶段走诚实降级分支（`render_audit.status == "skipped_tool_missing"`，输出 `status: "partial"`）；真实 PDF/PNG 导出渲染效果将在预装 `office-renderer` 的 Harbor 容器环境中完整触发与验证。
