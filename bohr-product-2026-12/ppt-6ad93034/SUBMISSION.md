# 好任务

科研人员在组会汇报、开题中期、项目评审与学术答辩中，常需将论文正文、实验数据表与图表转为结构清楚、可编辑且符合既定母版的演示文稿；或在已有讲稿上按受众、篇幅、语言指令做多轮局部修改。通用大模型直接处理该任务时，容易出现段落整段塞入导致文本框溢出、关键数值与单位抄错或随意取整、使用占位图替代真实实验图、覆盖母版配色与页脚样式、改一页破坏后续版式，以及多轮修改后缺少可核验的页级改动与证据映射记录等真实痛点。

# 好作品

本 Skill 提供一套纯 Python 3 标准库即可离线运行的学术 PPT 生成与外科手术式编辑工作流（路径固定于 `/skills/weekly-skill/scripts/`，与 `/app/work` 解耦），支持在安装 `python-pptx` 时进行额外交叉校验，并在缺失第三方 PPT 库时通过原生 OOXML（`zipfile` + `xml.etree.ElementTree`）稳定读写 `.pptx`：

1. **材料与模板索引（`scripts/ppt_workflow.py prepare`）**：通过 `scripts/material_parser.py` 递归解析 `/input/case.json`、`task.md`、`material.json`、`artifacts/slide-workorder.json`、PDF/Markdown/CSV/LaTeX/图片以及 `target-template.pptx`、`starting-deck.pptx`，提取动态 `output_contract`、目标页数、受众与时长约束、母版版式与既有形状 ID/名称，并建立数值与图表编号索引，产出 `/app/work/material_brief.md`、`/app/work/baseline_snapshot.json` 与 `/app/work/slide_plan_template.json`。
2. **模板继承生成与外科手术式编辑（`scripts/ooxml_pptx.py`）**：
   - 生成模式继承 `target-template.pptx`（或内置 16:9 学术清净模板）的母版、版式、主题字体配色与页脚区，插入真实图片（按像素宽高比等比缩放，避免拉伸裁切）、原生表格与演讲者备注；
   - 编辑模式通过 `keep`/`edit`/`add`/`delete`/`reorder` 操作仅改写目标幻灯片 XML 与备注，未改动页、母版与媒体资源按原字节完整保留。
3. **版式质检、预览导出与动态契约校验（`scripts/ppt_workflow.py finalize`、`scripts/layout_audit.py`、`scripts/validate_output.py`）**：自动检查越界、文本框溢出、形状重叠、WCAG 对比度、图片长宽比失真、数值来源回溯及逐页 diff；检测到 LibreOffice（`soffice`）与 PyMuPDF/`pdftoppm` 时导出真实 `presentation.pdf` 与逐页 PNG 预览，工具缺失时如实标记 `partial` 与 `exceptions` 而不伪造渲染件；最终校验 `/app/output/result.json` 对齐全部动态 `output_contract` 字段并保持严格有限 JSON。

适用边界：适用于基于给定离线科研材料、模板或起稿 `.pptx` 的结构规划、成稿生成、局部改写、图文表插入与版式核查；不执行联网文献检索，也不负责重新跑实验或重绘原始位图中的未知底层数据。

# 好效果

当前提交包已完成本地离线自测，未对平台 3 个固定正式案例的隐藏评分或榜单分数作任何推演或虚报（正式测评由 Harbor 平台在评测阶段运行）：

- 本地运行 `python -B -X utf8 tests/run_self_tests.py` 验证通过，覆盖：
  1. 无外部模板时从零生成多页学术 `.pptx`（含标题页、要点+真实 PNG 曲线图页、原生数据表页、演讲者备注），纯标准库生成产物可通过 `python-pptx` 无错读取；
  2. 外部 `target-template.pptx` 模板继承生成（保留自定义母版、版式、主题配色与页脚）及动态 `output_contract`（`list`/`dict`/`str`）；
  3. 对 `starting-deck.pptx` 执行外科手术式局部编辑（`keep` 页 XML 与 `slideMaster` 字节级保持不变，`edit`/`add`/`delete`/`reorder` 正确生效，逐页 `page_diff` 准确记录变动）；
  4. 版式与真实性审计拦截测试（主动检出越界、文本框溢出、形状重叠、低对比度与图片比例失真）；
  5. 异常输入与工具缺失诚实降级测试（损坏 `case.json` 返回 `input_error`、空材料返回 `insufficient_evidence`、无 LibreOffice 时诚实记录 `tool_unavailable` 与 `partial` 而不伪造 PDF、`validate_output.py` 拦截非有限浮点数 `NaN` 与敏感凭据模式）；
  6. 提交包合规检查（文件数、体积、允许扩展名白名单、UTF-8 编码、零 `__pycache__`、零二进制文件、零符号链接、零密钥）。
