# methods-statistics-review-sheet

对论文/科研材料做可复核的研究方法与统计审查：自动提取多格式稿件、定位章节/页码/图表、生成确定性统计一致性预审线索、校验引句真实性与缺陷严重度校准，并保留动态 `output_contract` 输出结构化 `result.json` 与 `审查单.md`。

## 安装 / 使用
1. 将本目录作为 Skill 安装（Harbor 评测环境位于 `/skills/weekly-skill`，入口为 `SKILL.md`）。
2. 第 1 步（提取与预审）：
```bash
python -B scripts/prepare_audit.py --case /input/case.json --out-dir /app/work
```
3. 审读 `/app/work/source_corpus.txt`、`/app/work/source_index.json` 与 `/app/work/audit_signals.json`，生成 `/app/work/findings.json`。
4. 第 2 步（核验、组装、终审与出单）：
```bash
python -B scripts/finalize_review.py --case /input/case.json --index /app/work/source_index.json --payload /app/work/findings.json --out /app/output/result.json --md-out /app/output/审查单.md
```

## 目录结构
- `SKILL.md`：入口规则与两步标准工作流。
- `references/checklist.md`：五检查面/六审查面、三类区分硬规则、可接受替代做法与严重度校准标准。
- `scripts/review_common.py`：共享常量、PDF/CJK 引句规范化与动态 `output_contract` 工具。
- `scripts/text_extract.py`：PDF（含 `pdftotext`/Python 解析与低文本密度 OCR 回退）、DOCX、TXT/MD/CSV/JSON/TeX 提取与段落/图表索引。
- `scripts/stats_audit.py`：确定性统计与算术预审（95% CI 与点估计/p 值一致性、GRIM 整数百分比核对、跨节样本量与 p 值冲突、多组未校正检验、因果越界措辞）。
- `scripts/prepare_audit.py`：第 1 步入口脚本。
- `scripts/check_findings.py`：多材料引句真值核验、p 值提示、严重度与重复根因告警。
- `scripts/assemble_result.py`：动态合并 `output_contract`（含顶层与 `result` 内嵌字段）并保留 `case_id`。
- `scripts/finalize_review.py`：第 2 步入口脚本（串联核验、组装、终审并渲染 `审查单.md`）。
- `validate_output.py`：最终结构与契约校验（支持 `--case` 与 `--index`）。
- `tests/run_self_tests.py`：离线功能与对抗自测套件。
- `SUBMISSION.md` / `GITHUB_URL.txt`：参赛说明与公开仓库地址。

## 快速自测
```bash
python -B -X utf8 tests/run_self_tests.py
```

## 最小调用示例（合成示例，非正式案例结果）
输入 `case.json`（节选）：
```json
{
  "case_id": "SYN-001",
  "task": "对论文做研究方法与统计审查",
  "materials": ["materials/demo.txt"],
  "output_contract": {
    "case_id": "",
    "result": {"findings": [], "coverage": [], "summary_result": ""},
    "evidence": [],
    "changes": [],
    "status": {"code": "success", "reason": ""},
    "uncertainties": []
  }
}
```
两步运行（在 Skill 根目录或指定绝对路径）：
```bash
python -B scripts/prepare_audit.py --case case.json --out-dir work
python -B scripts/finalize_review.py --case case.json --index work/source_index.json --payload findings.json --out result.json --md-out 审查单.md
```
成功输出摘要示例：
`FINALIZE: VALID (0 errors, 0 warnings) | findings=3 | quote_modes=['basic'] | out=result.json | md=审查单.md`

## 依赖与限制
- 仅使用 Python 标准库（`pdftotext`/`pypdf`/`fitz`/`pdftoppm`/`tesseract` 为可选环境增强，缺失时优雅降级并明确标注不可读状态）。
- `stats_audit.py` 仅生成待核线索，不替代审稿人的上下文专业判断；严禁编造页码、表号、数值或原文引句。
