---
name: patent-tech-literature-search
description: 专利与技术文献检索离线 Skill：从 /input/case.json 与材料目录读取号码/主题查询，输出可追溯的候选（含证据引文）、专利族归并、观察到的法律状态转述、gaps/uncertainties 与原始输出契约字段。仅使用输入提供的语料与材料，不联网、不访问付费数据库、不编造检索结果或法律状态；空结果/受限来源/缺元数据/接口冲突显式写入 gaps 并降级 status。
---

# 专利与技术文献检索（patent-tech-literature-search）

## 何时使用

任务要求依据输入提供的专利/文献记录与材料，完成专利与技术文献检索，输出可追溯候选、专利族、法律状态（仅记录所载）与缺口说明；或要求生成一个可被 DSH 运行的检索 Skill 包与结构化结果。

## 运行环境假设

- 平台把本目录安装到 `/skills/weekly-skill`，将案例放在 `/input/case.json`，要求把结果写到 `/app/output/result.json`（若平台/任务书另有路径，以任务书为准）。
- 工作目录可用 `/app/work` 暂存中间文件。
- 运行预算：≤64 次请求、≤900 秒、≤16384 tokens。
- 依赖：核心脚本只使用 Python 标准库，无需联网或 pip 安装。PDF 文本提取为可选能力，依次尝试 PyMuPDF（`fitz`）、`pypdf`、系统 `pdftotext`；三者都不可用时显式记 `pdf_parser_unavailable`，不影响其它格式。
- 所有文本与 JSON 均为 UTF-8 无 BOM；输出不得含 `__pycache__`、`.git`、二进制或符号链接。

## 第一步：读取案例与契约（inspect）

```bash
python -B /skills/weekly-skill/scripts/patent_search.py inspect \
  --input /input/case.json --out /app/work/inspect.json
```

`inspect.json` 给出：`case_id`、`output_contract_fields`、记录数/可用数/受限数、来源与初始 gaps。

- `output_contract` 可能是 dict、list 或纯文本（说明性句子），本工具会统一抽取字段名并记入 `output_contract_fields`。
- 字段无法从离线结果直接绑定时，**保留该字段为 `null`**，写入 `output_contract_unbound` 与 `uncertainties`，并把 `status` 降为 `partial`；不得伪造字段内容或假 `answered`。
- 输入材料（`materials`/`corpus_files` 等）按相对 `input_dir`（或 `material_base`）解析；缺失/不可解析写入 `gaps`，不补造。
- PDF 只检索解析器实际提取的页文本，按页生成记录并保留 `material_id/page/char_start/char_end`；扫描件、无文本层或部分空文本页分别记 `pdf_no_text_layer`/`pdf_pages_without_text`，禁止把 PDF 容器字节交给 generic 文本解析。

## 第二步：检索并生成 result.json（search）

```bash
python -B /skills/weekly-skill/scripts/patent_search.py search \
  --input /input/case.json --outdir /app/output
```

- 号码查询：自动规范化国家码/号码/种类码（US 10,123,456 B2、US-10123456-B2、10,123,456 等等价），按号码、申请号、优先权号、links 匹配语料记录；同时检索同族记录，不会把含年份/物理量（如 `Dendrite suppression 2020`、`In situ 2021`）的主题检索误判为专利号。
- 分类号（IPC/CPC）检索指导：IPC（国际专利分类）与 CPC（联合专利分类，含 `Y` 部交叉技术与更细分组）由部/大类/小类/大组/小组构成（如 `H01M 10/0562`、`Y02E 60/10`）。主题查询自动识别完整 IPC/CPC 符号与小类前缀，兼容有无空格写法（`H01M10/0562` ≡ `H01M 10/0562`），并支持与关键词、申请人、引证/关联号组合；`filters.ipc_prefix` / `cpc_prefix` 同样做空白归一化前缀匹配。
- 主题查询：对 title/abstract/claims/text/ipc/cpc/assignee/inventors/keywords 做加权词项匹配（英文词、IPC/CPC 符号与中文二元组），记录命中词项与证据引文（字段名 + 引文片段）。
- 权利要求要素对照（Claim-Element Mapping）：从记录 `claims` 或正文显式权利要求段（如 `What is claimed is:` / `权利要求书`）识别独立权利要求与从属权利要求（`depends_on`），按技术特征子句拆解要素并与查询词项对齐，输出 `claim_mappings`（附 `source_field`、原文引文与 PDF `source_location`）。仅作基于输入文本的要素对照，**不构成侵权判定、有效性或自由实施（FTO）结论**；无权利要求文本时在 `uncertainties` 记 `claims_text_missing`，绝不补造。
- 过滤条件（`filters`：日期范围、类型、受让人、ipc/cpc 前缀、必须/排除词、法律状态）同时作用于号码与主题查询。
- 专利族：依据优先级 显式 `family_id` > 共享申请号 > 共享全部优先权号 > 单条记录；每条族记录给出 `basis`、`members`、`primary_record_id`、`scope_note`，并保留 US 千分位逗号（如 `US 62/100,001`）不被误拆。
- 法律状态：只转述记录里写明的 `legal_status`（`basis=record_reported`、`verified_now=false`），并标出来源/日期缺失；同族内状态不一致时列出并列冲突（`legal_status_conflict`），不合并为单一结论；未提供状态写入 `legal_status_unknown` gap。
- 访问受限记录（`restricted/auth_required/rate_limited/...`）：不进入候选、不展示原文，写 `source_access_limited` gap。
- 输出顶层包含全部原始契约字段 + `case_id` + 通用字段：`status`（`answered|partial|insufficient_evidence|input_error`）、`result`（含候选、族、`claim_mappings`、法律状态检查、证据、覆盖与限制）、`sources`、`uncertainties`、`change_records`、`gaps`、`summary`、`counts`（`records_total = records_usable + records_blocked`）。
- PDF 提取与边界：依次尝试 PyMuPDF → `pypdf` → `pdftotext`；加密/受保护 PDF 记 `pdf_encrypted`；零文本层记 `pdf_no_text_layer`；部分空页记 `pdf_pages_without_text`；非 `Key: value` 的 USPTO 传真件 PDF 可保守抽取 `(10) Patent No.` / `(21) Appl. No.` 等编号而不把后续正文吞并进标题。PDF 候选和对应证据带 `source_location={material_id,page,char_start,char_end}`，偏移指向该页实际提取文本。

## 第三步：校验（validate）

```bash
python -B /skills/weekly-skill/scripts/patent_search.py validate \
  --result /app/output/result.json --input /input/case.json --strict
```

校验通过（exit 0，`valid=true`）后再结束；若失败，按报告修复（通常是证据引文与记录不符、候选未来自语料、契约字段缺失或 `answered` 却存在 gaps）。

## 红线（不可违背）

1. 只使用输入提供的记录、材料与查询；**不联网检索、不调用外部专利/文献数据库、不补造号码、标题、日期、权利要求或法律状态**。
2. 找不到的命中写 `no_hit` gap；没有法律状态写 `legal_status_unknown`；材料缺失写 `material_missing`；PDF 无解析器/无文本层写对应 gap；未给出数值/日期/字段就写 `null` 或省略，不猜测。
3. 法律状态仅是记录所载观察值，不构成法律意见或 FTO 结论；不宣称实时核验、不宣称最新/全球覆盖。
4. `status=answered` 仅当：契约字段全部绑定（无 unbound）、存在查询与候选、无 gaps、无法定状态冲突。
5. 通用字段与原始输出契约字段都要保留；契约字段名照抄；额外字段可加，但不得覆盖或删除契约字段。

## 示例（EXAMPLE ONLY，非平台正式案例）

- `examples/case-example.json`：自造 3 条记录（US grant、US application、综述文章）+ 2 个查询 + 日期过滤 + dict 契约。
- `examples/example-result.json`：上述示例的本地输出（`note` 首字段标明 EXAMPLE ONLY），用于展示结构与证据引文。
- 自测：`python -B -X utf8 tests/run_self_tests.py`（公开示例 + 20 个对抗/回归夹具，含 USPTO 式 PDF、文本层/无文本层 PDF、IPC/CPC 与权利要求要素对照）。

## 文件清单

- `SKILL.md`：本说明。
- `README.md`：包结构、运行方式、限制与证据边界。
- `SUBMISSION.md`：好任务 / 好作品 / 好效果三节与真实本地验证证据。
- `scripts/patent_search.py`：inspect / search / validate 子命令（纯标准库）。
- `scripts/validate_output.py`：结果结构与语料一致性校验。
- `examples/case-example.json`、`examples/example-result.json`：示例（EXAMPLE ONLY）。
- `tests/run_self_tests.py`：本地自测（21 组）。
