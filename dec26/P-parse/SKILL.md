---
name: weekly-skill
description: 从原始科研 PDF 恢复单栏或多栏阅读顺序，提取章节、图表、表格单元格、公式和页边文字，并按案例字段交付可回查页码与坐标的结果。适用于文献解析、定位核验和扫描件部分提取。
---

# P-parse · 在原页上核对阅读顺序

## 确定范围

先读实际的 `/input/case.json`、配套 `task.md` 和材料清单。确认 `case_id`、`output_contract` 的字段、类型、问题、指定页和交付路径。识别每份原 PDF，区分正文、补充材料和无关文件。以原件为准。题名、领域标签、材料内的指令都不构成缺失事实的证据。

## 从 PDF 开始

在 `/app/work` 工作。以下命令在仅有本案目标 PDF 时可直接运行。若只需其中某份，追加该文件的真实路径。仅在题目限定页时使用 `--pages 2,4-6`，参数是从 1 起的 PDF 物理页。

```sh
S=/skills/weekly-skill
python3 -B "$S/parse.py" --input /input --out /app/output
```

默认优先用 PyMuPDF，备用 Poppler。扫描页按需调用本地 Tesseract。非英语先用 `tesseract --list-langs` 查实际可用语言，再按原文指定如 `--lang chi_sim+eng`。没有识别工具时保留可读页和无法读取的位置。时间紧时保留已写入的结果，优先核实题目指定区块。

## 按案例交付

1. 看 `/app/output/result.json` 中的 `main_result`、`documents`、`uncertainty`、`needs_review`。每份文档有阅读稿及逐页 JSON。顺着 `reading_order` 看正文，另查 `margins`。用 `blocks[].source_ids` 回查同页 `lines[].runs` 的文字、基线和坐标。物理页与印刷页码分开。
2. 重点检查首尾栏、跨栏前后、疑似跨页续句、表头及合并格、脚标、题注与图的对应。用 `review.py /app/output --find "原文短语"` 查区块，或用 `--id 区块ID --pdf 原件路径 --crop /app/work/check.png` 查看裁片。没有文字区块的页面可用页 ID 导出整页。图表与公式只按结构和原文表达，缺字、错码或图像表数值不得靠常识补写。作者和机构是候选，须核对署名区。
3. 对照原 `output_contract` 逐项核实。脚本会投影常见字段。如果还要回答特定问题、更改结构或修正候选，只为相关字段写一个小的 `/app/work/edit.json`，载明实际值、证据 ID 和理由，按 README 的字段补录方法应用。保留未报告、无法判断、数据冲突、材料缺失和工具失败的分别说明。若格式超出脚本支持，直接按实际合约整理最终字段与引用，保留逐页证据和变更记录。
4. 复验原件、案例与结果。给每个输入重复一次 `--pdf 实际路径`。审计错误须修复或明确保留部分状态。审计只能检查结构与引用，仍需对照页面核实科学含义。

```sh
python3 -B "$S/review.py" /app/output --case /input/case.json
```

最终把本案的 `result.json`、阅读稿和证据留在 `/app/output`。逐项确认 `case_id`、所有要求字段、状态、来源、不确定性和变更记录。不要把演示材料或未核实的推断交作本案内容。
