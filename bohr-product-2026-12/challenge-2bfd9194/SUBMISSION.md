# 好任务

科研项目结题、合作方交接与资料库修复是科研工作流中最容易断链的环节：一批待整理资料通常混杂仪器原始数据、PDF 论文、BibTeX/RIS 书目、Markdown 笔记、伴随元数据表、行政版本说明（`CHANGELOG`/`VERSION_NOTES`）、别名映射、历史分析稿与已改名副本。真实痛点在于：

1. **同名不同物、异名同物**：仅按文件名去重会漏掉改名副本，遇到同名不同内容时甚至直接覆盖导致数据丢失。
2. **元数据缺乏出处**：只靠文件名猜测作者、年份、项目号或仪器型号极易出错，而真实元数据分散在 PDF `/Info`、BibTeX/RIS、Markdown frontmatter、伴随 CSV/JSON 表格与行政说明中。
3. **版本链误判与时间戳倒挂**：简单剥离尾部数字会把 `sample_01.csv`/`sample_02.csv` 或 `fig_1.png`/`fig_2.png` 误判为同一文件的不同版本；文件复制后还常出现旧版本 `mtime` 反超新版本的“时间戳倒挂”；跨文件名更名则只有行政版本说明或 frontmatter 才记录。
4. **静默跳过与不可复核**：批量处理时对无权限目录、符号链接、断链、损坏压缩包、畸形 BibTeX/RIS 静默跳过却报告“全部完成”，后续接手人无法独立复跑和核对。

本 Skill（`science-file-library`）面向上述真实高频场景，将盘点、内容与伴随元数据抽取（带字段级出处）、按内容哈希去重、三层证据融合的版本链重建、断链与孤立文件审计、安全目录归位、校验归档与可检索索引封装为可复用、可独立核验的工作流。**明确边界**：只复制不修改/删除源文件；不跟随符号链接；不联网同步私有 Zotero/云盘；不依据标签编造缺失元数据或语义结论。

# 好作品

## 核心架构与文件清单

- **入口协议** [`SKILL.md`](SKILL.md)：定义触发条件、Harbor 与本地 5 阶段执行协议（Phase 0–4）、安全与如实报告边界、`output_contract` 绑定与最小调用示例。
- **核心引擎** [`scripts/filelib.py`](scripts/filelib.py) + [`scripts/extractors.py`](scripts/extractors.py)（纯 Python 3 标准库实现，存在 `pypdf`/`PyPDF2`/`fitz`/`pdftotext` 时自动用于 PDF 增强抽取，否则回退内置 PDF `/Info` 与文本扫描器）：
  - `scan`：流式 1 MB 块 SHA-256、字节数、UTC `mtime`、POSIX 权限、目录深度、编码嗅探（`utf-8`/`utf-8-sig`/`gb18030`/`binary`）、空目录记录；通过 `os.walk(..., followlinks=False, onerror=...)` 捕获无权限目录与断链符号链接，杜绝静默跳过。
  - **多格式内容与伴随元数据抽取**：解析 PDF、BibTeX（`.bib`）、RIS（`.ris`）、Markdown YAML frontmatter 与内链/Wiki 链（支持含空格/URL 编码路径与有效目录链接）、伴随表格/清单（`.csv`/`.tsv`/`.json` 对象映射与数组/`.yaml` 列表）、行政版本与别名说明（`old -> new`、`supersedes`、`alias`、`deprecated`、支持反引号/引号与中文“更名为/重命名为”）以及 ZIP 完整性/zip-slip 安全检查；每个元数据字段强制记录 `metadata_sources[field]`。
  - **去重与碰撞保护**：严格按 64 位 SHA-256 分组精确副本，另将同 DOI 不同哈希条目记为 `near_duplicates`；同名不同内容绝不覆盖，自动追加 `__<sha256前8>` 并记 `conflict_renamed`；`keep_all` 下同目标同内容自动追加 `__dup<N>__<sha256前8>` 避免归档重名；路径/文件名在规划阶段即按 UTF-8 字节上限安全截断并保留唯一后缀。
  - **三层证据版本链**：融合显式图边（frontmatter `supersedes`、伴随表、行政版本说明）与严格显式版本标记（`_v1`/`_final`/`_final_v2`/`_修订版`/`_终稿`/`_副本`/日期戳，支持跨 `drafts/`/`final/`/`old/`/`archive/` 暂存目录聚类），不误合并 `sample_01`/`sample_02`；自动检测并告警 `mtime_version_inversion`，输出文本 `unified_diff` 增删行数与片段预览。
  - **断链审计、恢复与回滚清单、归档与检索**：生成 `manifest.json`、`operations.json`（含只复制不改源文件的 `rollback_manifest`）、`version_chains.json`、`broken_links.json`、`recovery_plan.json`、`provenance_ledger.jsonl`、`metadata_catalog.csv`、`index.json`、`HANDOFF_REPORT.md`、回读逐成员校验 SHA-256 的 `archive.zip`，以及自动适配 JSON Schema / 列表 / 嵌套键等任意 `output_contract` 结构的 `result.json`（仅必填未绑定字段降级 `status="partial"`，可选字段如实置 `null` 不误降级）。
  - `query` / `verify`：支持按关键词、作者、年份、DOI、项目、别名、最新版本查询 `index.json`，以及独立重算落盘文件与 `archive.zip` 全成员 SHA-256。
- **严格校验器** [`validate_output.py`](validate_output.py)：校验输出目录结构、计数一致、CSV/JSONL 卫生性、落盘与压缩包 SHA-256、状态诚实性、`--case` 契约绑定，以及 `--check-package` 包体积/编码/无二进制/无密钥审查。
- **可复用规范与模板**：[`references/field_dictionary.md`](references/field_dictionary.md)、[`references/directory_taxonomy.md`](references/directory_taxonomy.md)、[`references/recovery_playbook.md`](references/recovery_playbook.md)、[`templates/case_template.json`](templates/case_template.json)、[`templates/layout_presets.json`](templates/layout_presets.json)。

## 调用方式

```bash
python -B -X utf8 scripts/filelib.py run --case /input/case.json --out /app/output
python -B -X utf8 scripts/filelib.py verify --dir /app/output
python -B -X utf8 scripts/filelib.py query --dir /app/output --type latest_version --target report
python -B -X utf8 validate_output.py --dir /app/output --case /input/case.json
```

# 好效果

正式 3 案例测评与基础 Agent/Skill 对照由平台统一运行；本机在官方公开数据 `datasets: []` 不可得的前提下，构建了 13 组确定性自测（`tests/run_self_tests.py`）与 3 组本地合成对照批次（`tests/run_benchmark.py`，明示为本地合成验证夹具，不冒充官方成绩）。

## 1. 13 项自测与严格包校验（`python -B -X utf8 tests/run_self_tests.py`）

全部 **13/13 PASS**，且每项输出均通过 `filelib.py verify` 与 `validate_output.py` 全量哈希与契约验证：

1. `rich_multiformat_library`：9 个多格式文件（PDF/BibTeX/RIS/Markdown/伴随 CSV/行政说明/中文文件名/空目录），正确抽取内容与伴随元数据及出处、检出 1 组精确副本、1 条版本链、2 条断链，`query` 与 `verify` CLI 全部通过。
2. `missing_explicit_root`：显式配置不存在目录时如实返回 `status="input_error"` 与 `input_missing`。
3. `empty_directory`：空目录如实标注 `empty_input` 不确定性，不生成空归档。
4. `collisions_duplicates_dryrun_longnames`：覆盖 `--dry-run`（全量 `not_run` 且不落盘）、同名异容 `conflict_renamed`、同目标同容 `keep_all`（5 个唯一目标零归档重名）与 `drop_duplicates`（保留 4 份）、零字节 SHA-256、超长中文文件名截断保护。
5. `version_precision_and_mtime_inversion`：`sample_01/02` 与 `fig1/2` 不被误链；`mtime` 倒挂的 `protocol_v1/v2/final` 按语义正确排序并告警 `mtime_version_inversion`；行政说明跨名链 `old_draft_alpha.txt -> canonical_deliverable.txt` 与 `deprecated` 标记准确识别。
6. `malformed_and_corrupt_inputs`：检出畸形 BibTeX、未闭合 RIS、损坏 PDF、损坏 ZIP 与 zip-slip 路径逃逸（`../evil_escape.txt` 拒绝解包），同时安全解包合法 ZIP，并如实降级为 `status="partial"`。
7. `walk_onerror_and_symlink_handling`：验证 `os.walk(onerror=...)` 捕获无权限目录 `permission_denied_dir`，零静默跳过。
8. `output_contract_and_harbor_autodiscovery`：无显式 `root` 键时自动发现 `materials/`；兼容 JSON Schema 与字段对象列表两类 `output_contract`，未绑定必填字段如实置 `null` 并报告 `partial`。
9. `idempotent_rerun`：同输出目录二次运行全量识别 `already_present` 并通过哈希核验。
10. `relative_links_urlencoding_and_backtick_notes`：验证相对路径 `../` 同名消歧、目录内链、含空格/URL 编码 Markdown 链接、反引号包裹的行政版本说明及中文“更名为”别名解析，零误报断链。
11. `long_duplicate_chinese_and_staging_versions`：验证超长重复中文名零截断碰撞、跨 `drafts/`/`final/` 暂存目录版本链、`final_v2 > final_v1` 复合排序、日期戳 `mtime` 倒挂检测与跨项目 `latest_by_base` 无覆盖。
12. `companion_yaml_jsonmap_and_contract_variants`：验证 YAML 列表与 JSON 对象映射伴随元数据、`root="."` 自动排除顶层 `case.json`/`task.md`、JSON Schema 可选字段不误降级 `partial`、`rollback_manifest` 及 CLI 覆盖参数。
13. `package_hygiene`：`validate_output.py --check-package .` 通过（14 个 UTF-8 文本文件，均在严格扩展名白名单内，总计约 253 KB < 1.8 MB，0 二进制、0 符号链接、0 `__pycache__`、0 密钥泄露）。

## 2. 本地合成 A/B 对照（`python -B -X utf8 tests/run_benchmark.py`）

在同输入、同环境下对比“仅按文件名处理的朴素基线（Naive Filename Baseline）”与本 Skill（`science-file-library`）：

| 本地合成批次 | 指标 | 朴素基线 | 本 Skill | 真值 / 期望 |
|---|---|---:|---:|---:|
| **Batch A：多格式文献交接**（8 文件，含改名 PDF 副本、Bib/RIS、mtime 倒挂草稿、断链、fig_1/2） | 精确副本检出 / 版本链与最新版 / 内容元数据文件数 / 断链检出 / 归档哈希校验 | 0 / 2（误链 fig 且最新版误判 v1） / 0 / 0 / False | **1 / 1（准确识别 v2 并标 mtime 倒挂） / 6 / 2 / True** | 1 / 1（v2） / ≥5 / 2 / True |
| **Batch B：实验碰撞与版本说明**（9 文件，含同名异容 `results.csv`、`sample_01..03`、伴随表、跨名版本说明） | 误报副本 / 碰撞覆盖丢数据 / 版本链识别 / 内容与伴随元数据文件数 / 归档校验 | 1（误报） / **1（覆盖丢数据）** / 2（全误链且漏跨名链） / 0 / False | **0 / 0（哈希后缀保留两份） / 1（准确命中跨名链） / 3 / True** | 0 / 0 / 1 / ≥2 / True |
| **Batch C：对抗恢复审计**（7 文件，含畸形 Bib/RIS、损坏 ZIP、zip-slip、断链、长中文名、零字节） | 误报跨扩展名版本链 / 畸形与损坏诊断 / 断链检出 / 诚实状态与校验通过 | 1（误链 .bib/.ris） / 0 / 0 / False | **0 / 5（拒绝 zip-slip 与坏包） / 1 / `partial` + validator True** | 0 / ≥4 / 1 / `partial` + True |

## 诚实限制

- 不执行远程网盘/数据库/私有 Zotero 账号上传或 API 同步，所有操作限定于本地文件系统。
- 对纯扫描图像型 PDF，在未运行 OCR 前会如实标注 `pdf_no_extractable_text` 而不猜测正文；若运行环境具备 OCR 工具且任务明确要求提取扫描件正文，需按 `SKILL.md` 显式调用并登记出处。
- 若两个文件命名毫无关联且在行政说明、frontmatter、伴随元数据表中均无任何指向关系，本工具不会凭主观猜测强行建立语义版本链。
