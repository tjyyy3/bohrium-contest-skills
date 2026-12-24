# 专利与技术文献检索 Skill 包（challenge-ad3e9357）

面向「专利与技术文献检索」题：把输入提供的专利/技术文献记录（case.json 内联语料或材料目录中的 JSON/JSONL/CSV/TSV/TXT/MD/PDF）按号码与主题检索，输出**可追溯候选（含字段级证据引文）**、**专利族归并**、**观察到的法律状态转述**、**gaps/uncertainties/限制**，并原样保留题面 `output_contract` 要求的全部字段（dict/list/文本三种形状均支持，未绑定字段置 `null` 并降级状态）。

核心仅依赖 Python 标准库且无需联网；PDF 文本提取是可选能力，依次尝试 PyMuPDF（`fitz`）、`pypdf`、系统 `pdftotext`。不可用时记 `pdf_parser_unavailable`，加密/需密码 PDF 记 `pdf_encrypted`，扫描件/无文本层记 `pdf_no_text_layer`，部分空文本页记 `pdf_pages_without_text`；绝不把 PDF 容器字节交给 generic 文本路径。

## 包结构

```
challenge-ad3e9357/
├─ SKILL.md                     # Skill 说明（frontmatter + 触发/流程/契约/红线）
├─ README.md                    # 本文件
├─ SUBMISSION.md                # 好任务 / 好作品 / 好效果（三节）
├─ scripts/
│  ├─ patent_search.py          # inspect / search / validate 入口（核心纯标准库，PDF 解析器可选）
│  └─ validate_output.py        # result.json 结构与语料一致性校验
├─ examples/
│  ├─ case-example.json         # 自造示例（EXAMPLE ONLY，非平台正式案例）
│  └─ example-result.json       # 示例输出（带 EXAMPLE ONLY note）
└─ tests/
   └─ run_self_tests.py         # 21 组本地自测（公开示例 + 对抗夹具 + IPC/CPC + 权利要求对照 + PDF 回归）
```

## 安装与运行（平台假设）

1. 包被安装到 `/skills/weekly-skill`；案例在 `/input/case.json`（任务书给出的路径优先）。
2. 运行：

```bash
python -B /skills/weekly-skill/scripts/patent_search.py inspect --input /input/case.json --out /app/work/inspect.json
python -B /skills/weekly-skill/scripts/patent_search.py search  --input /input/case.json --outdir /app/output
python -B /skills/weekly-skill/scripts/patent_search.py validate --result /app/output/result.json --input /input/case.json --strict
```

3. 本地自测：`python -B -X utf8 tests/run_self_tests.py`（只用 Python 标准库，不联网）。

## 输出契约

- 顶层必有：`case_id`、`status`（`answered|partial|insufficient_evidence|input_error`）、`result`、`sources`、`uncertainties`、`change_records`、`queries`、`candidates`、`families`、`claim_mappings`、`legal_status_checks`、`coverage`、`limitations`、`gaps`、`summary`、`counts`、`warnings`、`errors`、`output_contract_fields`、`output_contract_unbound`、`result` 中的 `evidence`。
- 契约字段：`output_contract` 为 dict（字段名→说明）、list（字段名/对象）或文本说明时，都会抽取字段名并逐个出现在顶层；能映射到的字段绑定真实结果，映射不到的字段置 `null`、记入 `output_contract_unbound`、加 `output_contract_field_unbound` uncertainty，并将 status 降为 `partial`。
- 候选与权利要求要素对照：每条候选含 `record_id`、`publication_number`、`normalized_number`、`title`、`query_id`、`query_ids`、`match_modes`、`matched_terms`、`score`、`family_id`、`evidence`（`field`+`quote`，引文直接取自记录字段）。`claim_mappings` 列出独立/从属权利要求拆解与技术要素对齐；缺权利要求文本时记 `claims_text_missing`。PDF 候选及证据另含 `source_location={material_id,page,char_start,char_end}`，偏移指向实际提取页文本。
- 号码与分类号归一化：US/EP/CN/WO/JP/KR/DE/... 国家码 + 号码 + 可选种类码（A1/B2/C...），等价形式匹配到同一记录并保留 US 千分位逗号优先权号（如 `US 62/100,001`）；含年份/单位的主题检索不会被误判为号码；IPC/CPC（如 `H01M 10/0562`、`Y02E 60/10`）支持空白归一化与前缀过滤。
- 专利族：`basis` ∈ {`explicit_family_id`,`shared_application_number`,`shared_priority_number`,`single_record`}；`scope_note` 声明仅为观察到的关联，不是完整专利族或权利要求范围等价。
- 法律状态：`legal_status_checks` 每项 `basis=record_reported`、`verified_now=false`；缺来源/日期写 uncertainties；同族冲突写 `legal_status_conflict` 并保留并列；未知写 `legal_status_unknown` gap。

## 状态语义

| status | 含义 |
|---|---|
| `answered` | 契约字段全绑定、有查询与候选、无 gaps、无法律状态冲突 |
| `partial` | 有部分缺口（空命中/元数据缺失/来源受限/契约字段未绑定/冲突/无查询等），但已有可交付内容 |
| `insufficient_evidence` | 无可用记录或全部来源受限，无法形成候选 |
| `input_error` | 输入缺失/非法 JSON/顶层非对象；仍写出结构完整的结果，exit 2 |

## 证据边界与限制（必须如实转述）

- 离线：只检索输入语料与材料，不联网、不访问付费专利/文献数据库，不保证外部最新覆盖或全球范围。
- 法律状态：仅转述记录中写明的 observed 值与日期；**未实时核验官方登记**，不构成法律意见、有效性判断或 FTO 结论。
- 专利族：基于已提供记录及显式 `family_id`/申请号/优先权号归并；不是完整 DocDB/简单族，也不代表权利要求范围或法律效力等价。
- 受限来源（登录/付费/限流/接口失败）：不展示原文、不入候选，记 `source_access_limited` gap。
- WO 合并 OCR 记录可能字符/段落边界不自洽，保留提示（若输入含此类记录）。
- 证据引文均为输入记录中可直接核对的片段；没有引文/证据的查询结论不写入候选。

## 自测

`tests/run_self_tests.py`：21 组（T1 公开示例；T2 号码变体；T3 同族法律状态冲突；T4 受限来源；T5 法律状态缺失；T6 dict 契约+未映射字段；T7 list 契约；T8 文本契约；T9 无记录无契约；T10 非法 JSON；T11 顶层列表；T12 重复 record_id；T13 中文查询；T14 号码查询过滤；T15 材料文件与缺失；T16 无查询不得 answered；T17 临时自造文本层 PDF 的号码/主题命中与页内来源偏移；T18 临时自造无文本层 PDF 的诚实降级；T19 IPC/CPC 规范化与含年份主题不误判；T20 独立/从属权利要求要素对照与缺失诚实记录；T21 USPTO 式无 `Key: value` 前缀 PDF 提取与 strict 校验）。本地运行结果：21/21 通过（`python -B -X utf8 tests/run_self_tests.py`，exit 0）；未使用正式案例答案。
