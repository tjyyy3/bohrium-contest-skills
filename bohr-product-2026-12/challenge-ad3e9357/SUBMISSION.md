# 提交说明：专利与技术文献检索（challenge-ad3e9357）

## 好任务

- 任务要求在不联网、不访问付费数据库的前提下，只依据案例提供的语料完成专利/技术文献检索；缺失、受限、无文本层等信息必须显式记为缺口，不能补造。
- `case.json`（平台通常置于 `/input/case.json`）包含 `case_id`、查询（`query`/`queries`/`patent_number`/`topic`/`topics` 等）、内联记录或材料文件列表、可选 `filters` 与 `output_contract`。
- 材料目录由 `--input-dir` 指定（默认 case.json 所在目录或 `material_base`）。支持 JSON/JSONL/CSV/TSV/TXT/MD；PDF 通过可选离线解析器提取真实文本，扫描件或无文本层不伪造记录。
- 输出必须保留原始契约字段，并提供可追溯候选、证据、专利族、记录所载法律状态、覆盖范围与限制。

## 好作品

- 主结果为 `/app/output/result.json`（即 `--outdir` 下的 `result.json`）。顶层保留全部原始 `output_contract` 字段，并含 `case_id`、`status`、`result`、`sources`、`uncertainties`、`change_records`、`queries`、`candidates`、`families`、`claim_mappings`、`legal_status_checks`、`coverage`、`limitations`、`gaps`、`summary`、`counts`、`warnings` 与 `errors`。
- 候选含 `record_id`、原始/规范化号码、标题、命中词项与模式、查询 ID、分数、族 ID 和字段级原文引文。PDF 候选及证据另带 `source_location={material_id,page,char_start,char_end}`，可回到提取页文本核对。
- 号码查询支持常见格式归一化（含保留 US 千分位逗号优先权号、避免把含年份主题检索误判为专利号）；主题查询对标题、摘要、权利要求、正文、IPC/CPC 等字段加权匹配，并支持 IPC/CPC 空白归一化与前缀过滤；`claim_mappings` 提供基于原文的独立/从属权利要求要素对照（非法律意见）。
- 法律状态仅转述记录所载（`basis=record_reported`、`verified_now=false`）；缺失、冲突、受限来源、空命中和材料不可读均如实降级。PDF 依次尝试 PyMuPDF、pypdf、pdftotext；解析器不可用、加密或页面无文本时记对应 gap，绝不把 PDF 容器字节当作文本。
- 契约字段无法绑定时保留 `null` 并记 `output_contract_unbound`，状态降为 `partial`；`answered` 不用于有缺口的结果。

运行命令：

```bash
python -B scripts/patent_search.py inspect --input /input/case.json --out /app/work/inspect.json
python -B scripts/patent_search.py search --input /input/case.json --outdir /app/output
python -B scripts/patent_search.py validate --result /app/output/result.json --input /input/case.json --strict
```

## 好效果

以下仅为真实本地验证，不代表官方评测分数：

```bash
python -B -X utf8 tests/run_self_tests.py
# SUMMARY passed=21 failed=0 total=21

python -B -X utf8 scripts/patent_search.py search --input examples/case-example.json --outdir <临时目录>
python -B -X utf8 scripts/patent_search.py validate --result <临时目录>/result.json --input examples/case-example.json --strict
# valid=true；公开示例 status=answered
```

- 21 组自测覆盖号码/主题/IPC-CPC/族/权利要求要素对照/法律状态/契约/异常/材料用例，以及临时自造文本层 PDF、USPTO 式无前缀 PDF、无文本层 PDF 回归。
- 每个用例均经 strict validator（T16 用例为非 strict 结构校验）；公开示例重新生成后也经 strict validator。自测只使用临时目录，不包含正式案例答案。
