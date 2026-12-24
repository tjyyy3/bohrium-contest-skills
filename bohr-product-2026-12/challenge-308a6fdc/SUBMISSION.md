# 好任务

在真实科研论文写作中，大模型直接成稿常出现“写不实、引不对、全不起来、改不动”四类问题：自行补全样本量或显著性数值、将相关性写成因果、引用编号与参考文献条目错位或缺失 DOI、遗漏学科必需的声明字段，以及输出提纲而非可直接修改的文稿。本题围绕基于研究材料的学术论文写作，要求在保留事实来源、引用对应、章节结构与可编辑性的前提下产出最终文稿与可复核记录，并对材料缺失、跨材料冲突及待人工确认项作诚实标注。

# 好作品

本 Skill 采用“索引建账 + 约束起草 + 一致性复核与动态契约校验”的离线纯 Python 3 标准库工作流，路径与运行目录解耦（从 `/app/work` 直接调用 `/skills/weekly-skill/scripts/`）：

1. **输入与材料准备（`scripts/paper_workflow.py prepare`）**：通过 `scripts/material_parser.py` 兼容解析 `case.json`、`task.md` 及 `/input` 下的 Markdown/TXT/JSON/CSV/TSV/BibTeX/RIS/LaTeX/DOCX/PDF/SVG/图片等材料，动态识别 `dict`/`list`/`str` 多种形态的 `output_contract`，抽取数值、单位、样本量（`n`/`N`）、统计量（`p` 值/置信区间）、文献条目、实验设计线索及跨材料数值冲突，生成 `/app/work/material_brief.md` 与按契约字段预填的 `/app/work/draft_payload_template.json`。
2. **基于证据起草（`references/writing_rules.md`）**：Agent 依据材料索引与写作规则起草可编辑文稿（`/app/work/deliverable.md`）并填写 `/app/work/draft_payload.json`，显式标记 `[MISSING: ...]` 缺项与跨材料冲突，不编造数据或 DOI，不将观察性趋势升级为因果结论。
3. **一致性复核与交付校验（`scripts/paper_workflow.py finalize` 与 `scripts/validate_output.py`）**：`scripts/consistency_audit.py` 对成稿执行数值回溯核对、引文编号/BibTeX 键校验、`evidence_map` 来源校验与因果越界检查；`finalize` 动态对齐全部 `output_contract` 字段，写出严格有限 JSON 的 `/app/output/result.json` 与可编辑文稿产物，并调用 `validate_output.py` 完成契约、有限性、诚实状态与无敏感信息校验。

适用条件：基于给定离线科研材料完成论文章节撰写、实验结果与图注转写、文稿修订、引文对齐与结构补全；不执行联网文献检索，对无文本层扫描件 PDF 与光栅图片诚实标记需人工/视觉核查而不编造内容。

# 好效果

当前提交包已完成本地离线自测，未对平台隐藏评测案例或真实大赛榜单成绩做任何推演或虚报（平台 3 个固定正式案例仅在评测阶段由 Harbor 运行）。

本地执行 `python -B -X utf8 tests/run_self_tests.py`，全部自测用例通过，覆盖：
- 正常中英双语科研材料成稿、结果与图注转写、BibTeX/CSV/DOCX 解析及完整 `result.json` 与可编辑 `deliverable.md` 产出；
- 动态 `output_contract` 形态（`dict`、`list`、`str` 及缺失回退）；
- 边界与异常输入（损坏的 `case.json` 诚实返回 `status="input_error"`、缺失材料/无可读正文返回 `insufficient_evidence`、跨材料样本量冲突检测、未提供 `draft_payload.json` 时的降级 `partial` 处理）；
- 对抗性复核（成稿中出现材料外未支撑数字、未收录引用、观察性研究中的因果越界表述、非有限浮点数 `NaN` 拦截及 `validate_output.py` 拒绝不诚实状态）；
- 包体合规检查（文件数、总字节数、白名单扩展名、UTF-8 编码、零 `__pycache__`/符号链接/二进制/密钥）。
